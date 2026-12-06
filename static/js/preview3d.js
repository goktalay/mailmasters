// 3B model ön izlemesi (three.js). STEP / IGES / BREP dosyaları tarayıcıda OpenCascade (occt-import-js, WebAssembly) ile üçgenlenir.
// Kitaplıklar yalnız bir 3B dosya açıldığında yüklenir; dosya sunucudan başka bir yere gönderilmez.
import * as THREE from '../vendor/three/three.module.min.js';
import { OrbitControls } from '../vendor/three/OrbitControls.js';

export const MODEL_EXT = { stl: 'stl', obj: 'obj', ply: 'ply', glb: 'gltf', gltf: 'gltf', '3mf': '3mf', step: 'step', stp: 'step', iges: 'iges', igs: 'iges', brep: 'brep', brp: 'brep' };
const GREY = 0x9fb0c8;
const material = (color, vertexColors = false) => new THREE.MeshStandardMaterial({ color, vertexColors, metalness: 0.1, roughness: 0.65, side: THREE.DoubleSide });

// OpenCascade ayrı, görünmez bir çerçevede çalışır (bkz. static/js/occt-frame.js); model baytları postMessage ile gider, üçgenler geri gelir.
let occt = null, seq = 0;
function loadOcct() {
  return occt || (occt = new Promise((resolve, reject) => {
    const frame = document.createElement('iframe');
    frame.hidden = true; frame.src = '/static/occt-frame.html'; frame.title = '3B çekirdeği';
    const timer = setTimeout(() => fail(new Error('3B çekirdeği yüklenemedi')), 60000);
    const fail = e => { clearTimeout(timer); removeEventListener('message', on); frame.remove(); reject(e); };
    const on = e => {
      if (e.source !== frame.contentWindow || e.origin !== location.origin || !e.data?.occt) return;
      if (e.data.occt === 'ready') { clearTimeout(timer); removeEventListener('message', on); resolve(frame); } else fail(new Error('3B çekirdeği başlatılamadı'));
    };
    addEventListener('message', on);
    frame.onerror = () => fail(new Error('3B çekirdeği yüklenemedi'));
    document.body.append(frame);
  }).catch(e => { occt = null; throw e; }));
}
async function readCad(kind, buffer) {
  const frame = await loadOcct(), id = ++seq;
  return new Promise((resolve, reject) => {
    const on = e => {
      if (e.source !== frame.contentWindow || e.origin !== location.origin || e.data?.id !== id) return;
      removeEventListener('message', on);
      e.data.error ? reject(new Error(e.data.error)) : resolve(e.data.meshes);
    };
    addEventListener('message', on);
    frame.contentWindow.postMessage({ id, kind, buffer }, location.origin, [buffer]);
  });
}

async function build(kind, buf) {
  if (kind === 'stl') {
    const g = new (await import('../vendor/three/STLLoader.js')).STLLoader().parse(buf);
    g.computeVertexNormals();                                   // birçok STL'de normaller sıfır yazılır; yüzeyden yeniden hesaplanır
    return new THREE.Mesh(g, material(g.hasAttribute('color') ? 0xffffff : GREY, g.hasAttribute('color')));
  }
  if (kind === 'ply') {
    const g = new (await import('../vendor/three/PLYLoader.js')).PLYLoader().parse(buf);
    if (!g.hasAttribute('normal')) g.computeVertexNormals();
    if (!g.index && !g.hasAttribute('normal')) return new THREE.Points(g, new THREE.PointsMaterial({ size: 0.01, vertexColors: g.hasAttribute('color') }));
    return new THREE.Mesh(g, material(g.hasAttribute('color') ? 0xffffff : GREY, g.hasAttribute('color')));
  }
  if (kind === 'obj') {
    const o = new (await import('../vendor/three/OBJLoader.js')).OBJLoader().parse(new TextDecoder().decode(buf));
    o.traverse(m => { if (m.isMesh) m.material = material(GREY); });
    return o;
  }
  if (kind === 'gltf') {
    const { GLTFLoader } = await import('../vendor/three/GLTFLoader.js');
    return (await new Promise((ok, bad) => new GLTFLoader().parse(buf, '', ok, bad))).scene;
  }
  if (kind === '3mf') return new (await import('../vendor/three/3MFLoader.js')).ThreeMFLoader().parse(buf);
  const group = new THREE.Group();
  for (const m of await readCad(kind, buf)) {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(m.position, 3));
    if (m.normal) g.setAttribute('normal', new THREE.BufferAttribute(m.normal, 3));
    g.setIndex(new THREE.BufferAttribute(m.index, 1));
    if (!m.normal) g.computeVertexNormals();
    group.add(new THREE.Mesh(g, material(m.color ? new THREE.Color(m.color[0], m.color[1], m.color[2]) : GREY)));
  }
  return group;
}

/** Modeli stage içine çizer; dönen işlev kaynakları bırakır. */
export async function show3d(stage, url, ext) {
  const res = await fetch(url, { credentials: 'same-origin' });
  if (!res.ok) throw new Error('Dosya alınamadı');
  const object = await build(MODEL_EXT[ext], await res.arrayBuffer());

  const box = new THREE.Box3().setFromObject(object);
  if (box.isEmpty()) throw new Error('Modelde gösterilecek geometri yok');
  const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3());
  const radius = Math.max(size.length() / 2, 1e-6);

  const scene = new THREE.Scene();
  scene.add(object, new THREE.HemisphereLight(0xffffff, 0x445566, 1.6));
  const camera = new THREE.PerspectiveCamera(40, 1, radius / 100, radius * 100);
  const key = new THREE.DirectionalLight(0xffffff, 2.2);
  camera.add(key); key.position.set(1, 1.5, 2); scene.add(camera);        // ışık kamerayla döner: model her açıdan aydınlık
  camera.position.copy(center).add(new THREE.Vector3(1, 0.8, 1).normalize().multiplyScalar(radius * 2.6));

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(center); controls.update();
  const draw = () => renderer.render(scene, camera);
  controls.addEventListener('change', draw);
  const fit = () => { const w = stage.clientWidth || 1, h = stage.clientHeight || 1; renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); draw(); };
  const ro = new ResizeObserver(fit);

  const tris = (() => { let n = 0; object.traverse(m => { if (m.isMesh) n += (m.geometry.index ? m.geometry.index.count : m.geometry.attributes.position.count) / 3; }); return Math.round(n); })();
  const info = document.createElement('div');
  info.className = 'preview-note model-info';
  info.textContent = `${new Intl.NumberFormat('tr-TR').format(tris)} üçgen · ${[size.x, size.y, size.z].map(v => +v.toPrecision(4)).join(' × ')} birim · sürükle: döndür, tekerlek: yakınlaştır, sağ tık: kaydır`;
  renderer.domElement.className = 'model';
  stage.replaceChildren(renderer.domElement, info);
  ro.observe(stage); fit();
  return () => {
    ro.disconnect(); controls.dispose();
    object.traverse(m => { m.geometry?.dispose(); [].concat(m.material || []).forEach(x => x.dispose()); });
    renderer.dispose(); renderer.forceContextLoss();
  };
}
