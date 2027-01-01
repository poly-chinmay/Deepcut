# Can Blood run inside the Deepcut extension?

Yes. On 2027-01-01 this small Blood 0.0.30 function was compiled to WebAssembly and loaded as a new tab page in headless Chromium on Linux. It read 1,246 saved videos as JSON and picked the 496 that passed a view limit and a length limit, in 3.5 ms. JavaScript picked the same 496. The module is 73 KB, or 26 KB compressed.

It was one run, and it is not the real ranking code. Windows and macOS were not tried.

Build it with `blood build probe --target wasm32-unknown-unknown --emit cdylib -o extension/pick.wasm` (needs Clang and `wasm-ld`). To run it, copy Deepcut's `extension/saved-feed.json` into `extension/`, load that folder in Chrome and open a new tab. The result is in the tab's title.
