// Hands a paper from citrello.app's pages to the checker page and to the app, inside this browser only
// (IndexedDB, shared by the pages of citrello.app): the paper is never uploaded.
window.citrelloHandoff = (() => {
  const open = () => new Promise((resolve, reject) => {
    const r = indexedDB.open("citrello-handoff", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("files");
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
  const run = async (mode, fn) => {
    const db = await open();
    return new Promise((resolve, reject) => {
      const t = db.transaction("files", mode), req = fn(t.objectStore("files"));
      t.oncomplete = () => resolve(req && req.result);
      t.onerror = () => reject(t.error);
    });
  };
  return {
    // report: the website checker's full results for this paper (JSON text), so the app shows them without checking again
    put: (file, report) => run("readwrite", (s) => s.put({ name: file.name, type: file.type, blob: file, at: Date.now(), report: report || null }, "paper")),
    report: async () => {
      const x = await run("readonly", (s) => s.get("paper")).catch(() => null);
      return x && Date.now() - x.at <= 86400000 ? x.report || null : null;
    },
    get: async () => {  // a File again, or null (older than a day: forgotten)
      const x = await run("readonly", (s) => s.get("paper")).catch(() => null);
      if (!x || Date.now() - x.at > 86400000) return null;
      return new File([x.blob], x.name, { type: x.type });
    },
    clear: () => run("readwrite", (s) => s.delete("paper")).catch(() => {}),
  };
})();
