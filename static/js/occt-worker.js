// STEP / IGES / BREP okuyucu (Web Worker). OpenCascade ağır bir hesap yapar; ayrı iş parçacığında çalıştığı için arayüz kilitlenmez
// ve işlem yarıda kesilebilir. Bağlayıcısı çalışırken kod üretir ('unsafe-eval' ister): bu izin yalnız bu betiğin güvenlik
// politikasında vardır, uygulama sayfasında yoktur. Dosya baytları buraya gelir, üçgenler geri gider; ağa hiçbir şey gönderilmez.
/* global importScripts, occtimportjs */
let ready = null;
onmessage = async e => {
  const { id, kind, buffer } = e.data;
  try {
    postMessage({ id, stage: 'engine' });
    if (!ready) { importScripts('/static/vendor/occt/occt-import-js.js'); ready = occtimportjs({ locateFile: name => '/static/vendor/occt/' + name }); }
    const occt = await ready, bytes = new Uint8Array(buffer);
    postMessage({ id, stage: 'parse' });
    // büyük dosyada yüzeyler biraz daha kaba üçgenlenir: ön izleme için yeterli, belirgin biçimde hızlı
    const params = { linearDeflectionType: 'bounding_box_ratio', linearDeflection: bytes.length > 20e6 ? 0.004 : bytes.length > 5e6 ? 0.002 : 0.001, angularDeflection: 0.5 };
    const r = kind === 'step' ? occt.ReadStepFile(bytes, params) : kind === 'iges' ? occt.ReadIgesFile(bytes, params) : occt.ReadBrepFile(bytes, params);
    if (!r || !r.success || !r.meshes.length) throw new Error('Model okunamadı');
    postMessage({ id, stage: 'mesh' });
    const meshes = r.meshes.map(m => ({
      position: Float32Array.from(m.attributes.position.array), normal: m.attributes.normal ? Float32Array.from(m.attributes.normal.array) : null,
      index: Uint32Array.from(m.index.array), color: m.color || null,
    }));
    postMessage({ id, meshes }, meshes.flatMap(m => [m.position.buffer, m.index.buffer, ...(m.normal ? [m.normal.buffer] : [])]));
  } catch (err) { postMessage({ id, error: (err && err.message) || 'Model okunamadı' }); }
};
