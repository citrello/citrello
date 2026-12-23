// While a document's citations are made Citrello citations: a small animation of what can be done with its citations next
// (check the claim, find another reference). The papers in it are made up. `citrelloTour(box)` draws it and starts it;
// it returns a function that stops it.
(() => {
  const T = 17.5;  // seconds; everything shares one loop
  const CSS = `
  .tour { border: 1px solid var(--line); background: var(--card); border-radius: 14px; margin-top: 14px; padding: 12px 12px 10px; position: relative; overflow: hidden; animation: tourIn .5s .9s both; }
  @keyframes tourIn { from { opacity: 0; } }
  .tour .caps { display: grid; } .tour .caps > * { grid-area: 1/1; font: 400 18px/1.2 var(--serif); color: var(--cobalt); opacity: 0; }
  .tour .pg { background: var(--bg); border-radius: 10px; padding: 11px 12px; margin: 9px 0 10px; font: 14px/1.6 Georgia, "Times New Roman", serif; }
  .tour .ci { display: inline-grid; } .tour .ci > span { grid-area: 1/1; } .tour .ci span span { display: inline-block; white-space: nowrap; border-radius: 4px; line-height: 1.35; padding: 0 3px; margin: 0 -3px; }
  .tour .st { position: relative; height: 184px; } .tour .st > div { position: absolute; top: 0; right: 0; bottom: 0; left: 0; opacity: 0; }
  .tour .btn { border: 1px solid var(--line); background: var(--card); border-radius: 99px; padding: 9px; font-weight: 600; text-align: center; margin-bottom: 8px; }
  .tour .btn.p { background: var(--cobalt); border-color: var(--cobalt); color: #fff; } .tour .btn.s { display: inline-block; padding: 3px 11px; font-size: 12.5px; margin: 7px 0 0; } .tour .verdict + .btn { margin-top: 12px; }
  .tour .verdict { margin: 0; }
  .tour .doc { width: 128px; height: 166px; margin: 0 auto; border: 1px solid var(--line); border-radius: 6px; background: var(--bg); padding: 13px; position: relative; overflow: hidden; }
  .tour .doc i { display: block; height: 5px; border-radius: 3px; background: var(--line); margin-bottom: 7px; } .tour .doc i.h { height: 8px; background: var(--muted); opacity: .45; margin-bottom: 11px; }
  .tour .mark { position: absolute; left: 9px; right: 9px; top: 93px; height: 19px; background: #f6d646; border-radius: 4px; transform-origin: left; mix-blend-mode: multiply; }
  .tour .scan { position: absolute; left: 0; right: 0; top: 0; height: 30px; border-bottom: 2px solid var(--cobalt); } .tour .scan::before { content: ""; position: absolute; top: 0; right: 0; bottom: 0; left: 0; background: linear-gradient(transparent, var(--cobalt)); opacity: .16; }
  .tour .cd { border: 1px solid var(--line); border-radius: 10px; padding: 7px 10px; margin-bottom: 7px; background: var(--card); } .tour .cd b { display: block; font-size: 13.5px; } .tour .cd span { font-size: 12.5px; color: var(--muted); }
  .tour .cur { position: absolute; left: 0; top: 0; width: 22px; height: 22px; z-index: 3; opacity: 0; } .tour .cur svg { position: relative; display: block; width: 22px; height: 22px; filter: drop-shadow(0 1px 2px #0005); }
  .tour .tap { position: absolute; left: -10px; top: -11px; width: 26px; height: 26px; border-radius: 50%; background: #f6d646; opacity: 0; }
  .tour .ex { font-size: 11.5px; color: var(--muted); text-align: right; }
  @media (prefers-color-scheme: dark) { .tour .btn.p { color: #0f1730; } .tour .mark { mix-blend-mode: normal; opacity: .75; } }`;
  const lines = [100, 100, 70, 100, 88, 100, 62, 100, 100, 80].map((w) => `<i style="width:${w}%"></i>`).join("");
  const HTML = `
    <div class="caps"><div>When it’s ready, click a citation</div><div>Citrello reads the paper</div><div>Does it really say that?</div><div>If not, find one that does</div><div>One click, and it’s in your text</div></div>
    <div class="pg">Short naps improve memory in students <span class="ci"><span><span data-k="old">(Rivera et al., 2021)</span></span><span><span data-k="new">(Chen et al., 2019)</span></span></span></div>
    <div class="st">
      <div data-k="s1"><div class="btn p" data-k="check">Check the claim</div><div class="btn">Find another reference</div></div>
      <div data-k="s2"><div class="doc"><i class="h" style="width:75%"></i>${lines}<div class="mark" data-k="mark"></div><div class="scan" data-k="scan"></div></div></div>
      <div data-k="s3"><div class="verdict contradicts"><b>Rivera et al. (2021): ✗ Says something different</b>The paper found no effect on memory.<q>Naps did not change students’ memory scores.</q></div><div class="btn" data-k="another">Find another reference</div></div>
      <div data-k="s4"><div class="cd" data-k="p1"><b>Okafor (2020)</b><span>Sleep length and exam stress</span></div><div class="cd" data-k="p2"><b>Lindqvist et al. (2018)</b><span>Caffeine and attention in class</span></div><div class="cd" data-k="p3"><b>Chen et al. (2019)</b><span>Daytime naps and word recall</span></div></div>
      <div data-k="s5"><div class="verdict supports"><b>Chen et al. (2019): ✓ Supports it</b>Students who napped remembered more.<q>Recall was higher after a 20-minute nap.</q><div class="btn s" data-k="use">Use instead</div></div></div>
    </div>
    <div class="ex">Example</div>
    <div class="cur" data-k="cur"><div class="tap" data-k="tap"></div><svg viewBox="0 0 22 22"><path d="M3 2l14 8.2-6.2 1.5L8 17.6z" fill="#14213d" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/></svg></div>`;

  window.citrelloTour = (place) => {
    if (!document.getElementById("tourCss")) {
      const st = document.createElement("style"); st.id = "tourCss"; st.textContent = CSS; document.head.appendChild(st);
    }
    const box = document.createElement("div");
    box.className = "tour";
    box.setAttribute("role", "img");
    box.setAttribute("aria-label", "What you can do next: click a citation and check that its paper says it. If it doesn't, find a paper in your library that does, and use it instead.");
    box.innerHTML = HTML;
    place.appendChild(box);
    if (!box.animate) { box.remove(); return () => {}; }
    const $ = (k) => box.querySelector(`[data-k="${k}"]`), still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let anims = [], width = 0, over = false;

    function start() {
      const from = anims.length ? anims[0].currentTime : 0;
      anims.forEach((a) => a.cancel());
      anims = [];
      // move(element, [second, styles], ...)
      const move = (el, ...k) => {
        if (k[0][0] > 0) k.unshift([0, k[0][1]]);
        if (k[k.length - 1][0] < T) k.push([T, k[k.length - 1][1]]);
        anims.push(el.animate(k.map(([t, s]) => ({ offset: t / T, easing: "cubic-bezier(.4,0,.2,1)", ...s })), { duration: T * 1000, iterations: Infinity, fill: "both" }));
      };
      const scene = (el, a, b) => move(el, [a, { opacity: 0, transform: "translateY(8px)" }], [a + .35, { opacity: 1, transform: "translateY(0)" }],
        [b, { opacity: 1, transform: "translateY(0)" }], [b + .25, { opacity: 0, transform: "translateY(-6px)" }]);
      const at = [[.1, 2.9], [3.1, 5.7], [5.9, 9.1], [9.3, 12], [12.2, 16.7]];
      box.querySelectorAll(".caps > div").forEach((c, i) => scene(c, ...at[i]));
      at.forEach(([a, b], i) => scene($("s" + (i + 1)), i ? a : 1.35, b));
      move($("scan"), [3.4, { transform: "translateY(-32px)" }], [4.9, { transform: "translateY(170px)" }]);
      move($("mark"), [4.35, { transform: "scaleX(0)" }], [4.85, { transform: "scaleX(1)" }]);
      const none = "rgba(0,0,0,0)", lemon = "rgba(246,214,70,.53)", red = "rgba(229,72,77,.27)", green = "rgba(70,167,88,.33)";
      const c = (backgroundColor, opacity, y = 0) => ({ backgroundColor, opacity, transform: `translateY(${y}px)` });
      move($("old"), [1, c(none, 1)], [1.15, c(lemon, 1)], [5.9, c(lemon, 1)], [6.2, c(red, 1)], [13.9, c(red, 1)], [14.2, c(red, 0)], [17.1, c(none, 0)], [17.4, c(none, 1)]);
      move($("new"), [14.1, c(green, 0, 6)], [14.5, c(green, 1)], [16.7, c(green, 1)], [17.1, c(none, 0)]);
      const css = getComputedStyle(box), v = (n) => css.getPropertyValue(n).trim();
      [["p1", 9.9], ["p2", 10.5]].forEach(([k, t]) => move($(k), [t, { borderColor: v("--line"), opacity: 1 }], [t + .15, { borderColor: v("--cobalt"), opacity: 1 }],
        [t + .5, { borderColor: v("--cobalt"), opacity: 1 }], [t + .7, { borderColor: v("--line"), opacity: .4 }]));
      move($("p3"), [11.1, { borderColor: v("--line"), backgroundColor: v("--card") }], [11.4, { borderColor: v("--ok"), backgroundColor: v("--ok-soft") }]);
      // the pointer: from the corner to each thing it clicks
      const to = (k, fx) => {  // (where it is on the page, whatever is moving)
        let x = 0, y = 0, el = $(k); const w = el.offsetWidth, h = el.offsetHeight;
        for (; el && el !== box; el = el.offsetParent) { x += el.offsetLeft; y += el.offsetTop; }
        return `translate(${x + w * fx}px,${y + h * .55}px)`;
      };
      const cite = to("old", .6), check = to("check", .72), another = to("another", .72), use = to("use", .6), off = to("s1", .9);
      const p = (transform, opacity = 1) => ({ transform, opacity });
      move($("cur"), [.05, p(off, 0)], [.25, p(off)], [.95, p(cite)], [1.9, p(cite)], [2.5, p(check)], [2.95, p(check)], [3.15, p(check, 0)],
        [7.8, p(off, 0)], [8.05, p(off)], [8.7, p(another)], [9.15, p(another)], [9.35, p(another, 0)],
        [12.8, p(off, 0)], [13.05, p(off)], [13.6, p(use)], [14.2, p(use)], [14.4, p(use, 0)]);
      const taps = [];
      [1, 2.6, 8.8, 13.8].forEach((t) => taps.push([t - .02, p("scale(.25)", 0)], [t + .05, p("scale(.5)", .85)], [t + .35, p("scale(1.2)", 0)]));
      move($("tap"), ...taps);
      anims.forEach((a) => { a.currentTime = still ? 7400 : from; if (still) a.pause(); });
    }
    const fit = () => { if (!over && box.offsetWidth && box.offsetWidth !== width) { width = box.offsetWidth; start(); } };
    fit();
    addEventListener("resize", fit);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { width = 0; fit(); });  // text moves when they arrive
    return () => { over = true; removeEventListener("resize", fit); anims.forEach((a) => a.cancel()); box.remove(); };
  };
})();
