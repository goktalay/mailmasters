// STEP / IGES / BREP okuyucu çerçevesi. OpenCascade'in WebAssembly bağlayıcısı çalışırken kod üretir ('unsafe-eval' ister);
// bu izin yalnız bu çerçevenin güvenlik politikasında vardır, uygulama sayfasında yoktur. Çerçevede kullanıcı içeriği gösterilmez.
/* global occtimportjs */
const ready = occtimportjs({ locateFile: name => '/static/vendor/occt/' + name });
addEventListener('message', async e => {
  if (e.origin !== location.origin || e.source !== parent || !e.data || !e.data.buffer) return;
  const { id, kind, buffer } = e.data;
  try {
    const occt = await ready, bytes = new Uint8Array(buffer);
    const r = kind === 'step' ? occt.ReadStepFile(bytes, null) : kind === 'iges' ? occt.ReadIgesFile(bytes, null) : occt.ReadBrepFile(bytes, null);
    if (!r || !r.success || !r.meshes.length) throw new Error('Model okunamadı');
    const meshes = r.meshes.map(m => ({
      position: Float32Array.from(m.attributes.position.array), normal: m.attributes.normal ? Float32Array.from(m.attributes.normal.array) : null,
      index: Uint32Array.from(m.index.array), color: m.color || null,
    }));
    parent.postMessage({ id, meshes }, location.origin, meshes.flatMap(m => [m.position.buffer, m.index.buffer, ...(m.normal ? [m.normal.buffer] : [])]));
  } catch (err) { parent.postMessage({ id, error: err.message || 'Model okunamadı' }, location.origin); }
});
ready.then(() => parent.postMessage({ occt: 'ready' }, location.origin), err => parent.postMessage({ occt: 'failed', error: String(err) }, location.origin));
