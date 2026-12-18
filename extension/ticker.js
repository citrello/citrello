// Timers for the fetch page. A page that has been in the background for a while has its timers slowed by the
// browser (to once a minute), which made a long fetch crawl and look stopped; a worker's timers are not slowed.
onmessage = (e) => { setTimeout(() => postMessage(e.data), e.data.ms); };
