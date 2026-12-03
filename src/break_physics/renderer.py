"""ModernGL 4.3+ GPU renderer: 2D SDF raymarched soft shadows, Kawase bloom, SSBO 60k particles, and multi-hole lensing."""

from __future__ import annotations

import math
import moderngl
import numpy as np
import pygame


def compute_letterbox_viewport(
    win_w: int,
    win_h: int,
    target_w: int = 1280,
    target_h: int = 720,
    offset_xy: tuple[int, int] = (0, 0),
) -> tuple[int, int, int, int]:
    """Computes a centered 16:9 viewport inside any window resolution."""
    if win_w <= 0 or win_h <= 0:
        return (offset_xy[0], offset_xy[1], target_w, target_h)
    scale = min(win_w / target_w, win_h / target_h)
    vw = max(1, int(round(target_w * scale)))
    vh = max(1, int(round(target_h * scale)))
    vx = (win_w - vw) // 2 + offset_xy[0]
    vy = (win_h - vh) // 2 + offset_xy[1]
    return (vx, vy, vw, vh)


BG_VERT = """
#version 330
in vec2 in_pos;
out vec2 v_uv;
void main() {
    v_uv = in_pos * 0.5 + 0.5;
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

BG_FRAG = """
#version 330
in vec2 v_uv;
out vec4 f_color;

uniform float u_time;
uniform vec2 u_res;
uniform float u_grav_sign;
uniform float u_chaos;

void main() {
    vec2 px = vec2(v_uv.x * u_res.x, (1.0 - v_uv.y) * u_res.y);
    vec3 col = mix(vec3(0.025, 0.032, 0.055), vec3(0.050, 0.062, 0.105), v_uv.y);

    float scroll_y = u_time * 18.0 * u_grav_sign;
    vec2 g = abs(fract((px + vec2(0.0, scroll_y)) / 48.0 - 0.5) - 0.5) / fwidth((px + vec2(0.0, scroll_y)) / 48.0);
    float line = 1.0 - min(min(g.x, g.y), 1.0);
    vec3 grid_col = mix(vec3(0.10, 0.19, 0.32), vec3(0.50, 0.12, 0.34), u_chaos);
    col += grid_col * line * 0.25;

    f_color = vec4(col, 1.0);
}
"""

WORLD_VERT = """
#version 330
in vec2 in_pos;
in vec4 in_col;
out vec4 v_col;

uniform vec2 u_res;
uniform vec2 u_shake;

void main() {
    vec2 p = in_pos + u_shake;
    float nx = (p.x / u_res.x) * 2.0 - 1.0;
    float ny = 1.0 - (p.y / u_res.y) * 2.0;
    v_col = in_col;
    gl_Position = vec4(nx, ny, 0.0, 1.0);
}
"""

WORLD_FRAG = """
#version 330
in vec4 v_col;
out vec4 f_color;
void main() {
    f_color = v_col;
}
"""

PARTICLE_VERT = """
#version 430

struct Particle {
    vec4 pos_vel;
    vec4 color;
    vec4 meta;
};

layout(std430, binding = 0) readonly buffer Particles {
    Particle particles[];
};

in vec2 in_quad;

out vec2 v_local;
out vec4 v_col;

uniform vec2 u_res;
uniform vec2 u_shake;

void main() {
    Particle p = particles[gl_InstanceID];
    if (p.meta.w < 0.5) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        v_local = vec2(0.0);
        v_col = vec4(0.0);
        return;
    }

    vec2 pos = p.pos_vel.xy + in_quad * p.meta.x + u_shake;
    float nx = (pos.x / u_res.x) * 2.0 - 1.0;
    float ny = 1.0 - (pos.y / u_res.y) * 2.0;

    float alpha = p.color.a;
    if (p.meta.w < 1.5 && p.meta.z > 0.0) {
        alpha *= clamp(p.meta.y / p.meta.z, 0.0, 1.0);
    }

    v_local = in_quad * 2.0;
    v_col = vec4(p.color.rgb, alpha);
    gl_Position = vec4(nx, ny, 0.0, 1.0);
}
"""

PARTICLE_FRAG = """
#version 430
in vec2 v_local;
in vec4 v_col;
out vec4 f_color;

void main() {
    float r2 = dot(v_local, v_local);
    if (r2 > 1.2) discard;
    float glow = exp(-r2 * 1.85);
    f_color = vec4(v_col.rgb * (0.85 + 0.65 * glow), v_col.a * glow);
}
"""

LIGHT_FRAG = """
#version 430
in vec2 v_uv;
out vec4 f_color;

layout(std430, binding = 1) readonly buffer Platforms {
    vec4 platforms[]; // x, y, w, h
};

uniform int u_num_platforms;
uniform int u_num_lights;
uniform vec4 u_lights_pos[6]; // xy = pos in px, z = radius, w = intensity
uniform vec4 u_lights_col[6]; // rgb
uniform vec2 u_res;

float sdBox(vec2 p, vec2 b) {
    vec2 d = abs(p) - b;
    return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
}

float sceneSDF(vec2 p) {
    float min_d = 9999.0;
    for (int i = 0; i < u_num_platforms; i++) {
        vec4 r = platforms[i];
        // Ignore thin outer screen border walls for nicer lighting
        if (r.z <= 26.0 || r.w <= 26.0) continue;
        vec2 center = r.xy + r.zw * 0.5;
        vec2 half_ext = r.zw * 0.5;
        float d = sdBox(p - center, half_ext);
        min_d = min(min_d, d);
    }
    return min_d;
}

float raymarchShadow(vec2 ro, vec2 light_pos) {
    vec2 delta = light_pos - ro;
    float max_t = length(delta);
    if (max_t < 4.0) return 1.0;
    vec2 rd = delta / max_t;
    float t = 4.0;
    float shadow = 1.0;
    for (int s = 0; s < 14; s++) {
        if (t >= max_t - 4.0) break;
        float d = sceneSDF(ro + rd * t);
        if (d < 0.5) return 0.14;
        shadow = min(shadow, 5.0 * d / t);
        t += clamp(d, 6.0, 58.0);
    }
    return clamp(shadow, 0.14, 1.0);
}

void main() {
    vec2 px = vec2(v_uv.x * u_res.x, (1.0 - v_uv.y) * u_res.y);
    vec3 accum = vec3(0.48, 0.52, 0.62); // base ambient

    float inside = sceneSDF(px);
    for (int i = 0; i < u_num_lights; i++) {
        vec2 lp = u_lights_pos[i].xy;
        float rad = u_lights_pos[i].z;
        float inten = u_lights_pos[i].w;
        float dist = length(lp - px);
        if (dist < rad) {
            float att = pow(1.0 - dist / rad, 1.75) * inten;
            float sh = (inside < 0.0) ? 0.55 : raymarchShadow(px, lp);
            accum += u_lights_col[i].rgb * att * sh;
        }
    }

    f_color = vec4(accum, 1.0);
}
"""

BLOOM_EXTRACT_FRAG = """
#version 330
in vec2 v_uv;
out vec4 f_color;
uniform sampler2D u_tex;
void main() {
    vec3 c = texture(u_tex, v_uv).rgb;
    float lum = dot(c, vec3(0.2126, 0.7152, 0.0722));
    vec3 bright = max(c - vec3(0.55), vec3(0.0)) * smoothstep(0.42, 0.95, lum);
    f_color = vec4(bright * 1.35, 1.0);
}
"""

BLOOM_BLUR_FRAG = """
#version 330
in vec2 v_uv;
out vec4 f_color;
uniform sampler2D u_tex;
uniform vec2 u_texel;
uniform float u_offset;
void main() {
    vec2 o = u_texel * u_offset;
    vec3 sum = texture(u_tex, v_uv).rgb * 4.0;
    sum += texture(u_tex, v_uv + vec2(-o.x, -o.y)).rgb;
    sum += texture(u_tex, v_uv + vec2( o.x, -o.y)).rgb;
    sum += texture(u_tex, v_uv + vec2(-o.x,  o.y)).rgb;
    sum += texture(u_tex, v_uv + vec2( o.x,  o.y)).rgb;
    f_color = vec4(sum / 8.0, 1.0);
}
"""

POST_VERT = """
#version 330
in vec2 in_pos;
out vec2 v_uv;
void main() {
    v_uv = in_pos * 0.5 + 0.5;
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

POST_FRAG = """
#version 330
in vec2 v_uv;
out vec4 f_color;

uniform sampler2D u_scene;
uniform sampler2D u_light;
uniform sampler2D u_bloom;
uniform vec2 u_res;
uniform float u_time;
uniform float u_glitch;
uniform float u_warp_pulse;
uniform float u_tilt;
uniform float u_mirror;
uniform float u_crack;
uniform int u_num_holes;
uniform vec4 u_holes[4];

void main() {
    vec2 uv = v_uv;

    float mirror_trans = sin(clamp(u_mirror, 0.0, 1.0) * 3.14159265);
    if (u_mirror >= 0.5) {
        uv.x = 1.0 - uv.x;
    }
    if (mirror_trans > 0.01) {
        uv.x += sin(uv.y * 42.0 + u_time * 32.0) * 0.025 * mirror_trans;
    }

    if (abs(u_tilt) > 0.0005) {
        vec2 c = uv - 0.5;
        c.x *= u_res.x / u_res.y;
        float s = sin(u_tilt);
        float co = cos(u_tilt);
        c = vec2(c.x * co - c.y * s, c.x * s + c.y * co);
        c.x *= u_res.y / u_res.x;
        uv = c + 0.5;
    }

    float hole_mask = 0.0;
    float ring_glow = 0.0;
    for (int h = 0; h < u_num_holes; h++) {
        vec2 h_uv = vec2(u_holes[h].x / u_res.x, 1.0 - (u_holes[h].y / u_res.y));
        vec2 delta = uv - h_uv;
        vec2 aspect_delta = vec2(delta.x * (u_res.x / u_res.y), delta.y);
        float dist = length(aspect_delta);
        float r_norm = u_holes[h].w / u_res.y;
        if (dist < r_norm * 0.84) {
            hole_mask = 1.0;
        } else {
            float lens = (r_norm * r_norm * 2.15) / max(dist * dist, 0.0015);
            lens = clamp(lens, 0.0, 0.22);
            float ang = lens * 2.5;
            float s = sin(ang);
            float co = cos(ang);
            vec2 dir = normalize(aspect_delta);
            vec2 twisted = vec2(dir.x * co - dir.y * s, dir.x * s + dir.y * co);
            uv -= vec2(twisted.x * (u_res.y / u_res.x), twisted.y) * lens * 0.36;
            ring_glow += exp(-abs(dist - r_norm * 1.15) * 95.0);
        }
    }

    if (u_glitch > 0.01) {
        float row = floor(uv.y * 44.0);
        float rnd = fract(sin(row * 127.1 + floor(u_time * 45.0) * 311.7) * 43758.5453);
        if (rnd > 0.65) {
            uv.x += (rnd - 0.8) * 0.08 * u_glitch;
        }
    }

    if (u_warp_pulse > 0.01) {
        vec2 d = uv - 0.5;
        float l = length(d);
        uv += normalize(d + 1e-5) * sin(l * 36.0 - u_time * 18.0) * 0.012 * u_warp_pulse;
    }

    float ca = 0.0012 + 0.009 * u_glitch + 0.004 * u_warp_pulse;
    vec2 dir_ca = (uv - 0.5) * ca;
    vec2 suv = clamp(uv, 0.001, 0.999);
    float r = texture(u_scene, clamp(uv + dir_ca, 0.001, 0.999)).r;
    float g = texture(u_scene, suv).g;
    float b = texture(u_scene, clamp(uv - dir_ca, 0.001, 0.999)).b;
    vec3 col = vec3(r, g, b);

    // Apply 2D raymarched shadow/lighting + additive Kawase bloom
    vec3 light = texture(u_light, suv).rgb;
    vec3 bloom = texture(u_bloom, suv).rgb;
    col = col * light + bloom * 0.85;

    col = mix(col, vec3(0.01, 0.0, 0.03), hole_mask);
    col += vec3(0.58, 0.25, 1.0) * ring_glow * 1.15;

    float vig = smoothstep(0.96, 0.25, length((v_uv - 0.5) * vec2(1.15, 1.0)));
    col *= mix(0.76, 1.0, vig);
    col *= 0.97 + 0.03 * sin(v_uv.y * u_res.y * 1.5);

    // Brief impact screen crack shader in Impossible Mode
    if (u_crack > 0.01) {
        vec2 origin = vec2(0.84, 0.80);
        vec2 dp = (v_uv - origin) * vec2(u_res.x / u_res.y, 1.0);
        float d = length(dp);
        float ang = atan(dp.y, dp.x);
        float rays = abs(sin(ang * 7.0 + sin(d * 24.0) * 0.8));
        float crack_line = smoothstep(0.035, 0.0, rays * max(d, 0.02)) * smoothstep(0.32, 0.01, d);
        float ring = smoothstep(0.006, 0.0, abs(d - 0.09)) + smoothstep(0.005, 0.0, abs(d - 0.19));
        col += vec3(0.82, 0.92, 1.0) * clamp(crack_line + ring * 0.65, 0.0, 1.0) * 0.55 * clamp(u_crack, 0.0, 1.0);
    }

    f_color = vec4(col, 1.0);
}
"""

HUD_FRAG = """
#version 330
in vec2 v_uv;
out vec4 f_color;
uniform sampler2D u_hud;
void main() {
    f_color = texture(u_hud, vec2(v_uv.x, 1.0 - v_uv.y));
}
"""


class GLRenderer:
    """Multi-pass GPU renderer with 2D SDF shadows, Kawase bloom, SSBO particles, and multi-hole lensing."""

    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.width = width
        self.height = height
        try:
            self.ctx = moderngl.create_context(require=430)
        except Exception as exc:
            raise RuntimeError(
                f"OpenGL 4.3+ is required to run LAWBREAKER // 404 GPU physics.\n"
                f"Please update your graphics driver or switch from a software/VM adapter.\n\nDetails: {exc}"
            ) from exc
        self.ctx.enable(moderngl.BLEND)
        self.ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)

        # Full-res scene FBO
        self.scene_tex = self.ctx.texture((width, height), 4)
        self.scene_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.scene_fbo = self.ctx.framebuffer(color_attachments=[self.scene_tex])

        # Quarter-res 2D raymarched lightmap FBO (320x180)
        self.light_w, self.light_h = width // 4, height // 4
        self.light_tex = self.ctx.texture((self.light_w, self.light_h), 4)
        self.light_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.light_fbo = self.ctx.framebuffer(color_attachments=[self.light_tex])

        # Half/Quarter-res Kawase bloom FBOs
        self.bw, self.bh = width // 2, height // 2
        self.bloom_tex_a = self.ctx.texture((self.bw, self.bh), 4)
        self.bloom_tex_a.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.bloom_fbo_a = self.ctx.framebuffer(color_attachments=[self.bloom_tex_a])

        self.bloom_tex_b = self.ctx.texture((self.bw // 2, self.bh // 2), 4)
        self.bloom_tex_b.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.bloom_fbo_b = self.ctx.framebuffer(color_attachments=[self.bloom_tex_b])

        # HUD overlay texture
        self.hud_tex = self.ctx.texture((width, height), 4)
        self.hud_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)

        quad_ndc = np.array(
            [-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, -1.0, 1.0, 1.0, -1.0, 1.0, 1.0],
            dtype=np.float32,
        )
        self.quad_vbo = self.ctx.buffer(quad_ndc.tobytes())

        self.bg_prog = self.ctx.program(vertex_shader=BG_VERT, fragment_shader=BG_FRAG)
        self.bg_vao = self.ctx.vertex_array(self.bg_prog, [(self.quad_vbo, "2f", "in_pos")])

        self.light_prog = self.ctx.program(vertex_shader=POST_VERT, fragment_shader=LIGHT_FRAG)
        self.light_vao = self.ctx.vertex_array(self.light_prog, [(self.quad_vbo, "2f", "in_pos")])

        self.bloom_extract_prog = self.ctx.program(vertex_shader=POST_VERT, fragment_shader=BLOOM_EXTRACT_FRAG)
        self.bloom_extract_vao = self.ctx.vertex_array(self.bloom_extract_prog, [(self.quad_vbo, "2f", "in_pos")])

        self.bloom_blur_prog = self.ctx.program(vertex_shader=POST_VERT, fragment_shader=BLOOM_BLUR_FRAG)
        self.bloom_blur_vao = self.ctx.vertex_array(self.bloom_blur_prog, [(self.quad_vbo, "2f", "in_pos")])

        self.post_prog = self.ctx.program(vertex_shader=POST_VERT, fragment_shader=POST_FRAG)
        self.post_vao = self.ctx.vertex_array(self.post_prog, [(self.quad_vbo, "2f", "in_pos")])

        self.hud_prog = self.ctx.program(vertex_shader=POST_VERT, fragment_shader=HUD_FRAG)
        self.hud_vao = self.ctx.vertex_array(self.hud_prog, [(self.quad_vbo, "2f", "in_pos")])

        self.max_world_verts = 48_000
        self.world_prog = self.ctx.program(vertex_shader=WORLD_VERT, fragment_shader=WORLD_FRAG)
        self.world_vbo = self.ctx.buffer(reserve=self.max_world_verts * 6 * 4, dynamic=True)
        self.world_vao = self.ctx.vertex_array(
            self.world_prog,
            [(self.world_vbo, "2f 4f", "in_pos", "in_col")],
        )

        p_quad = np.array(
            [-0.5, -0.5, 0.5, -0.5, -0.5, 0.5, -0.5, 0.5, 0.5, -0.5, 0.5, 0.5],
            dtype=np.float32,
        )
        self.p_quad_vbo = self.ctx.buffer(p_quad.tobytes())
        self.particle_prog = self.ctx.program(vertex_shader=PARTICLE_VERT, fragment_shader=PARTICLE_FRAG)
        self.particle_vao = self.ctx.vertex_array(
            self.particle_prog,
            [(self.p_quad_vbo, "2f", "in_quad")],
        )

        self._tri_scratch = np.zeros((self.max_world_verts, 6), dtype=np.float32)
        self._tri_count = 0
        self._last_hud_bytes: bytes | None = None

    def begin_batch(self) -> None:
        self._tri_count = 0

    def push_rect(self, x: float, y: float, w: float, h: float, color: tuple[float, float, float, float]) -> None:
        if self._tri_count + 6 > self.max_world_verts:
            return
        r, g, b, a = color
        x2, y2 = x + w, y + h
        c = self._tri_count
        arr = self._tri_scratch
        arr[c + 0] = (x, y, r, g, b, a)
        arr[c + 1] = (x2, y, r, g, b, a)
        arr[c + 2] = (x2, y2, r, g, b, a)
        arr[c + 3] = (x, y, r, g, b, a)
        arr[c + 4] = (x2, y2, r, g, b, a)
        arr[c + 5] = (x, y2, r, g, b, a)
        self._tri_count += 6

    def push_triangle(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        p2: tuple[float, float],
        color: tuple[float, float, float, float],
    ) -> None:
        if self._tri_count + 3 > self.max_world_verts:
            return
        r, g, b, a = color
        c = self._tri_count
        arr = self._tri_scratch
        arr[c + 0] = (p0[0], p0[1], r, g, b, a)
        arr[c + 1] = (p1[0], p1[1], r, g, b, a)
        arr[c + 2] = (p2[0], p2[1], r, g, b, a)
        self._tri_count += 3

    def push_circle(
        self,
        cx: float,
        cy: float,
        radius: float,
        color: tuple[float, float, float, float],
        segments: int = 24,
    ) -> None:
        if self._tri_count + segments * 3 > self.max_world_verts:
            return
        r, g, b, a = color
        arr = self._tri_scratch
        c = self._tri_count
        step = math.tau / segments
        for i in range(segments):
            a0 = i * step
            a1 = (i + 1) * step
            arr[c + 0] = (cx, cy, r, g, b, a)
            arr[c + 1] = (cx + math.cos(a0) * radius, cy + math.sin(a0) * radius, r, g, b, a)
            arr[c + 2] = (cx + math.cos(a1) * radius, cy + math.sin(a1) * radius, r, g, b, a)
            c += 3
        self._tri_count = c

    def push_raw_triangles(self, verts: np.ndarray) -> None:
        n = int(verts.shape[0])
        if n == 0 or self._tri_count + n > self.max_world_verts:
            return
        self._tri_scratch[self._tri_count : self._tri_count + n] = verts
        self._tri_count += n

    def render_frame(
        self,
        time_sec: float,
        shake: tuple[float, float],
        grav_sign: float,
        chaos: float,
        glitch: float,
        warp_pulse: float,
        tilt_rad: float,
        holes_list: list[tuple[float, float, float, float]],
        lights: list[tuple[float, float, float, float, float, float, float]],  # x,y,rad,inten,r,g,b
        particle_ssbo: moderngl.Buffer,
        plat_ssbo: moderngl.Buffer,
        num_platforms: int,
        max_particles: int,
        hud_surface: pygame.Surface,
        mirror: float = 0.0,
        crack: float = 0.0,
        viewport_offset: tuple[int, int] = (0, 0),
    ) -> None:
        # 1. Scene Pass
        self.scene_fbo.use()
        self.ctx.clear(0.02, 0.03, 0.05, 1.0)
        self.ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)

        self.bg_prog["u_time"].value = time_sec
        self.bg_prog["u_res"].value = (float(self.width), float(self.height))
        self.bg_prog["u_grav_sign"].value = grav_sign
        self.bg_prog["u_chaos"].value = chaos
        self.bg_vao.render()

        if self._tri_count > 0:
            self.world_vbo.write(self._tri_scratch[: self._tri_count].tobytes())
            self.world_prog["u_res"].value = (float(self.width), float(self.height))
            self.world_prog["u_shake"].value = shake
            self.world_vao.render(mode=moderngl.TRIANGLES, vertices=self._tri_count)

        # Additive SSBO particles
        self.ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE)
        particle_ssbo.bind_to_storage_buffer(0)
        self.particle_prog["u_res"].value = (float(self.width), float(self.height))
        self.particle_prog["u_shake"].value = shake
        self.particle_vao.render(mode=moderngl.TRIANGLES, vertices=6, instances=max_particles)

        # 2. Raymarched 2D Soft Shadow & Lighting Pass
        self.light_fbo.use()
        self.ctx.blend_func = (moderngl.ONE, moderngl.ZERO)
        plat_ssbo.bind_to_storage_buffer(1)
        n_lights = min(6, len(lights))
        l_pos = [(0.0, 0.0, 1.0, 0.0)] * 6
        l_col = [(0.0, 0.0, 0.0, 1.0)] * 6
        for i in range(n_lights):
            lx, ly, lrad, lint, lr, lg, lb = lights[i]
            l_pos[i] = (lx, ly, lrad, lint)
            l_col[i] = (lr, lg, lb, 1.0)
        self.light_prog["u_num_platforms"].value = num_platforms
        self.light_prog["u_num_lights"].value = n_lights
        self.light_prog["u_lights_pos"].value = l_pos
        self.light_prog["u_lights_col"].value = l_col
        self.light_prog["u_res"].value = (float(self.width), float(self.height))
        self.light_vao.render()

        # 3. Kawase Bloom Extract + Downsample/Upsample Blur
        self.bloom_fbo_a.use()
        self.scene_tex.use(location=0)
        self.bloom_extract_prog["u_tex"].value = 0
        self.bloom_extract_vao.render()

        self.bloom_fbo_b.use()
        self.bloom_tex_a.use(location=0)
        self.bloom_blur_prog["u_tex"].value = 0
        self.bloom_blur_prog["u_texel"].value = (1.0 / self.bw, 1.0 / self.bh)
        self.bloom_blur_prog["u_offset"].value = 1.5
        self.bloom_blur_vao.render()

        self.bloom_fbo_a.use()
        self.bloom_tex_b.use(location=0)
        self.bloom_blur_prog["u_tex"].value = 0
        self.bloom_blur_prog["u_texel"].value = (1.0 / (self.bw // 2), 1.0 / (self.bh // 2))
        self.bloom_blur_prog["u_offset"].value = 2.5
        self.bloom_blur_vao.render()

        # 4. Final Post-Process Composition
        self.ctx.screen.use()
        dw, dh = self.width, self.height
        try:
            win_w, win_h = pygame.display.get_window_size()
            if win_w > 0 and win_h > 0:
                dw, dh = win_w, win_h
        except pygame.error:
            pass
        self.ctx.viewport = (0, 0, dw, dh)
        self.ctx.clear(0.0, 0.0, 0.0, 1.0)
        self.ctx.viewport = compute_letterbox_viewport(dw, dh, self.width, self.height, viewport_offset)
        self.ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)

        self.scene_tex.use(location=0)
        self.light_tex.use(location=1)
        self.bloom_tex_a.use(location=2)
        self.post_prog["u_scene"].value = 0
        self.post_prog["u_light"].value = 1
        self.post_prog["u_bloom"].value = 2
        self.post_prog["u_res"].value = (float(self.width), float(self.height))
        self.post_prog["u_time"].value = time_sec
        self.post_prog["u_glitch"].value = glitch
        self.post_prog["u_warp_pulse"].value = warp_pulse
        self.post_prog["u_tilt"].value = tilt_rad
        self.post_prog["u_mirror"].value = mirror
        self.post_prog["u_crack"].value = crack

        n_holes = min(4, len(holes_list))
        h_pad = [(0.0, 0.0, 0.0, 1.0)] * 4
        for i in range(n_holes):
            h_pad[i] = holes_list[i]
        self.post_prog["u_num_holes"].value = n_holes
        self.post_prog["u_holes"].value = h_pad
        self.post_vao.render()

        # 5. Composite Crisp HUD Overlay (skip CPU flip; skip upload when unchanged)
        hud_bytes = pygame.image.tobytes(hud_surface, "RGBA", False)
        if hud_bytes != self._last_hud_bytes:
            self.hud_tex.write(hud_bytes)
            self._last_hud_bytes = hud_bytes
        self.hud_tex.use(location=0)
        self.hud_prog["u_hud"].value = 0
        self.hud_vao.render()

    def release(self) -> None:
        """Releases the ModernGL context so subsequent windows/tests can reinitialize cleanly."""
        ctx = getattr(self, "ctx", None)
        if ctx is not None:
            try:
                ctx.release()
            except Exception:
                pass
            self.ctx = None  # type: ignore[assignment]
