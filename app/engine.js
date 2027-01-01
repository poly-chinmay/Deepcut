// The ranking engine in the page: app/engine.wasm, built from engine/ by engine/build.sh.
//
//   const engine = await loadEngine("engine.wasm");        // an address, or the file's bytes
//   const response = engine.rank(request);                 // formats: docs/architecture.md
//
// rank() is a plain call. It throws an Error if the request is malformed, and works again after that.
export async function loadEngine(source) {
  const bytes = typeof source === "string" || source instanceof URL ? await (await fetch(source)).arrayBuffer() : source;
  const module = await WebAssembly.compile(bytes);
  let wasm;
  const start = () => {
    wasm = new WebAssembly.Instance(module, {}).exports;
    wasm.__wasm_call_ctors?.();
  };
  start();

  function rank(request) {
    const text = new TextEncoder().encode(JSON.stringify(request));
    try {
      const from = wasm.blood_alloc(text.length, 16) >>> 0;
      if (!from) throw new Error("There is not enough memory to rank this.");
      new Uint8Array(wasm.memory.buffer).set(text, from);
      const packed = BigInt.asUintN(64, wasm.rank(from, text.length));
      wasm.blood_free(from, text.length);
      if (!packed) throw new Error("The engine could not read the request.");
      const at = Number(packed >> 32n), length = Number(packed & 0xffffffffn);
      // The memory can have grown during the call, so the view is made after it.
      const answer = new TextDecoder().decode(new Uint8Array(wasm.memory.buffer, at, length));
      wasm.blood_free(at, length);
      return JSON.parse(answer);
    } catch (e) {
      if (e instanceof WebAssembly.RuntimeError) start();   // a crashed instance can't be used again
      throw e;
    }
  }
  return { rank };
}
