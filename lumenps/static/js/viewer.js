// One WebGL canvas for every map: relight, normal, colour, height and checks.
// All views share pan and zoom, so a detail stays put while you switch maps.

const VERT = `#version 300 es
in vec2 p; out vec2 s; void main(){ s = p; gl_Position = vec4(p, 0., 1.); }`;

const FRAG = `#version 300 es
precision highp float;
in vec2 s; out vec4 o;
uniform sampler2D uImg, uN, uA, uR, uM;
uniform vec2 uView, uCentre;      // image fractions per half screen, image centre
uniform vec3 uL; uniform float uAmbient, uShine, uMode, uCut; uniform vec3 uStage;
vec3 toLin(vec3 c){ return mix(c/12.92, pow((c+.055)/1.055, vec3(2.4)), step(.04045, c)); }
vec3 toSrgb(vec3 c){ c = clamp(c, 0., 1.); return mix(c*12.92, 1.055*pow(c, vec3(1./2.4))-.055, step(.0031308, c)); }
void main(){
  vec2 uv = uCentre + vec2(s.x, -s.y)*uView;
  if(uv.x<0.||uv.y<0.||uv.x>1.||uv.y>1.){ o = vec4(uStage,1.); return; }
  float a = texture(uM, uv).r;
  if(uMode < .5){
    vec3 n = normalize(texture(uN, uv).rgb*2.-1.);
    vec3 alb = toLin(texture(uA, uv).rgb);
    float d = max(dot(n,uL),0.);
    vec3 c = alb*(uAmbient + (1.-uAmbient)*d*1.35);
    vec3 h = normalize(uL+vec3(0,0,1));
    float r = clamp(texture(uR,uv).r,.05,1.), a2 = r*r*r*r, nh = max(dot(n,h),0.), q = nh*nh*(a2-1.)+1.;
    float nv = max(n.z,.05), k = r*r*.5;
    float g = 1./((d*(1.-k)+k)*(nv*(1.-k)+k));
    c += uShine*d*(a2/(3.14159*q*q))*g*.25*(.04+.96*pow(1.-max(h.z,0.),5.))*3.;
    o = vec4(mix(uStage, toSrgb(c), a), 1.);
  } else {
    vec3 c = texture(uImg, uv).rgb;
    o = vec4(mix(c, mix(uStage, c, a), uCut), 1.);
  }
}`;

function compile(gl, type, src) {
  const sh = gl.createShader(type);
  gl.shaderSource(sh, src); gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(sh));
  return sh;
}
const image = src => new Promise((ok, no) => {
  const im = new Image(); im.decoding = 'async';
  im.onload = () => ok(im); im.onerror = () => no(new Error('This map could not be loaded.')); im.src = src;
});

export class Viewer {
  constructor(canvas, { onLight, onZoom } = {}) {
    this.canvas = canvas;
    this.onLight = onLight; this.onZoom = onZoom;
    this.light = { angle: 2.2, height: 40, ambient: 0.12, shine: 0.6 };
    this.mode = 'relight'; this.zoom = 1; this.cx = 0.5; this.cy = 0.5;
    this.w = this.h = 1; this.tex = {}; this.src = {}; this.token = 0; this.pointers = new Map();
    this.gl = canvas.getContext('webgl2', { alpha: false, antialias: false });
    if (!this.gl) throw new Error('no-webgl');
    this.setup();
    const on = (t, f, o) => canvas.addEventListener(t, f, o);
    on('webglcontextlost', e => e.preventDefault());
    on('webglcontextrestored', () => { this.setup(); this.tex = {}; for (const [u, im] of Object.entries(this.src)) this.upload(u, im); this.draw(); });
    on('pointerdown', e => this.down(e)); on('pointermove', e => this.move(e));
    for (const t of ['pointerup', 'pointercancel']) on(t, e => { this.pointers.delete(e.pointerId); this.pinch = null; canvas.classList.remove('grab'); });
    on('wheel', e => { e.preventDefault(); this.zoomAt(Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0016)), ...this.local(e)); }, { passive: false });
    on('dblclick', e => this.zoom > 1.01 ? this.fit() : this.zoomAt(4, ...this.local(e)));
    on('contextmenu', e => e.preventDefault());
    on('keydown', e => this.key(e));
    this.ro = new ResizeObserver(() => this.draw()); this.ro.observe(canvas);
  }
  setup() {
    const gl = this.gl, p = gl.createProgram();
    gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, VERT)); gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(p); gl.useProgram(p);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const l = gl.getAttribLocation(p, 'p'); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, 2, gl.FLOAT, false, 0, 0);
    this.u = new Proxy({}, { get: (c, k) => c[k] ??= gl.getUniformLocation(p, k) });
    ['uImg', 'uN', 'uA', 'uR', 'uM'].forEach((n, i) => gl.uniform1i(this.u[n], i));
  }
  upload(unit, im) {
    const gl = this.gl, i = ['uImg', 'uN', 'uA', 'uR', 'uM'].indexOf(unit);
    this.src[unit] = im;
    if (this.tex[unit]) gl.deleteTexture(this.tex[unit]);
    this.tex[unit] = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, this.tex[unit]);
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, im);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    for (const w of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, w, gl.CLAMP_TO_EDGE);
  }
  // sources: {uN,uA,uR,uM} for relight, {uImg,uM} for a plain map
  async show(mode, sources, size, cut) {
    const token = ++this.token;
    const names = Object.keys(sources);
    const imgs = await Promise.all(names.map(n => this.src[n]?.src === new URL(sources[n], location).href ? this.src[n] : image(sources[n])));
    if (token !== this.token) return false;
    names.forEach((n, i) => { if (this.src[n] !== imgs[i] || !this.tex[n]) this.upload(n, imgs[i]); });
    const fresh = this.w !== size[0] || this.h !== size[1];
    this.mode = mode; this.cut = cut; [this.w, this.h] = size;
    this.ready = true;
    this.canvas.classList.toggle('relight', mode === 'relight');
    if (fresh) this.fit(); else this.draw();
    return true;
  }
  base() {                       // css px per image px when fitted
    const r = this.canvas.getBoundingClientRect(), pad = Math.min(32, r.width * 0.04);
    return Math.max(1e-4, Math.min((r.width - 2 * pad) / this.w, (r.height - 2 * pad) / this.h));
  }
  local(e) { const r = this.canvas.getBoundingClientRect(); return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2]; }
  fit() { this.zoom = 1; this.cx = this.cy = 0.5; this.draw(); this.onZoom?.(this); }
  actual() { this.zoomAt(1 / (this.base() * this.zoom * (devicePixelRatio || 1)), 0, 0); }
  zoomAt(f, x = 0, y = 0) {
    const b = this.base(), max = Math.max(4, 8 / (b * (devicePixelRatio || 1)));
    const z = Math.min(max, Math.max(1, this.zoom * f)), k0 = b * this.zoom, k1 = b * z;
    this.cx += x / this.w * (1 / k0 - 1 / k1); this.cy += y / this.h * (1 / k0 - 1 / k1);
    this.zoom = z; this.clamp(); this.draw(); this.onZoom?.(this);
  }
  pan(dx, dy) { const k = this.base() * this.zoom; this.cx -= dx / k / this.w; this.cy -= dy / k / this.h; this.clamp(); this.draw(); }
  clamp() {
    const r = this.canvas.getBoundingClientRect(), k = this.base() * this.zoom;
    const lim = (c, view, size) => { const half = view / (2 * k * size); return half >= 0.5 ? 0.5 : Math.min(1.04 - half, Math.max(half - 0.04, c)); };
    this.cx = lim(this.cx, r.width, this.w); this.cy = lim(this.cy, r.height, this.h);
  }
  down(e) {
    this.canvas.setPointerCapture(e.pointerId); this.pointers.set(e.pointerId, [e.clientX, e.clientY]);
    this.panning = this.mode !== 'relight' || e.button !== 0 || e.shiftKey || this.pointers.size > 1;
    if (this.panning) this.canvas.classList.add('grab'); else this.aim(e);
  }
  move(e) {
    const last = this.pointers.get(e.pointerId); if (!last) return;
    this.pointers.set(e.pointerId, [e.clientX, e.clientY]);
    if (this.pointers.size === 2) {
      const [a, b] = [...this.pointers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      const mid = this.local({ clientX: (a[0] + b[0]) / 2, clientY: (a[1] + b[1]) / 2 });
      if (this.pinch) { this.zoomAt(d / this.pinch.d, ...mid); this.pan(mid[0] - this.pinch.mid[0], mid[1] - this.pinch.mid[1]); }
      this.pinch = { d, mid };
    } else if (this.panning) this.pan(e.clientX - last[0], e.clientY - last[1]);
    else this.aim(e);
  }
  aim(e) {                       // the light sits where you point: centre = overhead, edge = grazing
    const [x, y] = this.local(e), r = this.canvas.getBoundingClientRect();
    const d = Math.min(1, Math.hypot(x, y) / (Math.min(r.width, r.height) * 0.48));
    this.setLight({ angle: Math.atan2(-y, x), height: Math.round(88 - 80 * d) });
  }
  setLight(v) { Object.assign(this.light, v); this.draw(); this.onLight?.(this.light); }
  key(e) {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (step && this.mode === 'relight' && !e.shiftKey) {
      if (step[0]) this.setLight({ angle: this.light.angle - step[0] * 0.12 });
      else this.setLight({ height: Math.min(88, Math.max(8, this.light.height - step[1] * 4)) });
    } else if (step) this.pan(-step[0] * 60, -step[1] * 60);
    else if (e.key === '+' || e.key === '=') this.zoomAt(1.4);
    else if (e.key === '-') this.zoomAt(1 / 1.4);
    else if (e.key === '0') this.fit();
    else return;
    e.preventDefault();
  }
  draw() { this.raf ||= requestAnimationFrame(() => { this.raf = 0; this.render(); }); }
  render() {
    const gl = this.gl, c = this.canvas; if (!this.ready || gl.isContextLost()) return;
    const dpr = Math.min(devicePixelRatio || 1, 2), w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
    if (!w || !h) return;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    gl.viewport(0, 0, w, h);
    const k = this.base() * this.zoom, L = this.light, el = L.height * Math.PI / 180, u = this.u;
    gl.uniform2f(u.uView, c.clientWidth / (2 * k * this.w), c.clientHeight / (2 * k * this.h));
    gl.uniform2f(u.uCentre, this.cx, this.cy);
    gl.uniform3f(u.uL, Math.cos(L.angle) * Math.cos(el), Math.sin(L.angle) * Math.cos(el), Math.sin(el));
    gl.uniform1f(u.uAmbient, L.ambient); gl.uniform1f(u.uShine, L.shine);
    gl.uniform1f(u.uMode, this.mode === 'relight' ? 0 : 1); gl.uniform1f(u.uCut, this.cut ? 1 : 0);
    gl.uniform3f(u.uStage, 0.235, 0.235, 0.235);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  percent() { return Math.round(this.base() * this.zoom * (devicePixelRatio || 1) * 100); }
  dispose() {
    this.token++; this.ready = false; this.ro.disconnect(); cancelAnimationFrame(this.raf);
    this.gl.getExtension('WEBGL_lose_context')?.loseContext(); this.src = {};
  }
}
