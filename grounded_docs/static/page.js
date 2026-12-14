const $ = (id) => document.getElementById(id);
const stage = $("stage");
const input = $("question");
const still = matchMedia("(prefers-reduced-motion: reduce)");
const narrow = matchMedia("(max-width: 52rem)");
let messages = JSON.parse($("messages").textContent);

const say = (key, values = {}) =>
  messages[key].replace(/\{(\w+)\}/g, (_, name) => values[name]);

/* The places of the island: where to look, and what a message from there is printed on. */

const WORLD = 1700;
const PLACES = {
  harbour: { x: 430, y: 520, width: 520, material: "ticket" },
  bunkhouse: { x: 1250, y: 310, width: 400, material: "wristband" },
  workshop: { x: 770, y: 410, width: 390, material: "metal" },
  turbine: { x: 190, y: 690, width: 480, material: "metal" },
  shore: { x: 1590, y: 520, width: 380, material: "board" },
  laboratory: { x: 1410, y: 420, width: 350, material: "bottle" },
  radio: { x: 1085, y: 120, width: 470, material: "tape" },
  kitchen: { x: 945, y: 345, width: 390, material: "slate" },
  overview: { x: 1050, y: 430, width: 1150, material: "ticket" },
};
const CHAPTERS = {
  "arrivals-and-stay": "harbour",
  "power-and-heating": "workshop",
  "shore-safety": "shore",
  "water-sampling": "laboratory",
  communications: "radio",
  "kitchen-and-supplies": "kitchen",
};
const PAGES = {
  "Rooms and quiet hours": "bunkhouse",
  "Where the electricity comes from": "turbine",
  "Planned maintenance": "turbine",
};

const placeOf = ({ document: name, heading }) => PAGES[heading] ?? CHAPTERS[name] ?? "overview";

/* The camera. Three layers move by different amounts, which gives the depth. */

const [far, world, near] = ["far", "world", "near"].map((name) => stage.querySelector(`.${name}`));
let looking = null;

function lookAt(name) {
  looking = name;
  for (const place of stage.querySelectorAll(".place")) {
    place.classList.toggle("visiting", place.dataset.place === name);
  }
  if (!name) {
    for (const layer of [far, world, near]) layer.style.transform = "";
    return;
  }
  const { x, y, width } = PLACES[name];
  const view = { width: stage.clientWidth, height: $("scene").clientHeight };
  const frame = narrow.matches
    ? { x: view.width / 2, y: view.height * 0.84, width: view.width * 0.9 }
    : { x: view.width * 0.75, y: view.height * 0.5, width: view.width * 0.5 };

  const box = { left: parseFloat(getComputedStyle(world).left), width: parseFloat(getComputedStyle(world).width) };
  const unit = box.width / WORLD;
  const top = view.height - 900 * unit;
  const zoom = frame.width / width / unit;
  const moveX = frame.x - box.left - x * unit * zoom;
  const moveY = frame.y - top - y * unit * zoom;
  const move = (layer, share, size) => {
    layer.style.transform = `translate(${moveX * share}px, ${moveY * share}px) scale(${size})`;
  };
  move(far, 0.2, 1 + (zoom - 1) * 0.25);
  move(world, 1, zoom);
  move(near, 1.35, zoom * 1.2);
}

addEventListener("resize", () => {
  if (looking) lookAt(looking);
});
new IntersectionObserver(([entry]) => {
  stage.classList.toggle("asleep", !entry.isIntersecting);
}).observe(stage);

/* Asking. */

let running = new AbortController();

$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  ask(input.value.trim());
});

for (const list of [$("tries"), $("books")]) {
  list.addEventListener("click", ({ target }) => {
    const button = target.closest("button");
    if (!button) return;
    input.value = button.dataset.ask ?? button.textContent;
    stage.scrollIntoView();
    $("ask").requestSubmit();
  });
}

async function ask(question) {
  running.abort();
  running = new AbortController();
  const { signal } = running;
  clear();
  enter();

  try {
    const response = await fetch("/v1/answers/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal,
    });
    if (!response.ok) {
      trouble(...describeFailure(response));
      return;
    }
    let finished = false;
    for await (const { name, data } of readEvents(response.body)) {
      if (name === "text") $("answer").append(data.text);
      if (name === "citation") cite(data);
      if (name === "done") {
        finished = true;
        finish(data);
      }
    }
    if (!finished) trouble("cut_off");
  } catch (error) {
    if (error.name !== "AbortError") trouble("unreachable");
  }
}

function clear() {
  notice = null;
  stage.classList.remove("lost-in-fog");
  $("answer").replaceChildren();
  $("detail").textContent = "";
  $("sources").replaceChildren();
}

/** Moves the question to the top of the sheet, where the title was. */
function enter() {
  $("result").hidden = false;
  if (stage.classList.contains("asked")) return;
  const before = $("ask").getBoundingClientRect().top;
  stage.classList.add("asked");
  if (still.matches) return;
  const travelled = before - $("ask").getBoundingClientRect().top;
  $("ask").animate([{ transform: `translateY(${travelled}px)` }, { transform: "none" }], {
    duration: 1100,
    easing: "cubic-bezier(0.5, 0, 0.15, 1)",
  });
  // The field crosses the space of the answer, so the answer waits for it.
  $("result").animate([{ opacity: 0 }, { opacity: 0, offset: 0.65 }, { opacity: 1 }], 1100);
}

/* What the page itself has to say. It is kept as a key, so that a change of
   language can say it again. */

let notice = null;

function trouble(key, values) {
  notice = { key, values };
  $("sources").replaceChildren();
  showNotice();
}

function showNotice() {
  if (!notice) return;
  $("answer").textContent = say(notice.key, notice.values);
  $("detail").textContent = notice.key === "fog" ? say("fog_detail", notice.values) : "";
}

function describeFailure(response) {
  if (response.status === 429) {
    return ["too_many", { seconds: response.headers.get("Retry-After") }];
  }
  return response.status === 422 ? ["invalid"] : ["broken"];
}

async function* readEvents(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();
    for (const block of blocks) {
      const lines = block.split("\n");
      const name = lines.find((line) => line.startsWith("event: "))?.slice(7);
      const data = lines.find((line) => line.startsWith("data: "))?.slice(6);
      if (name && data) yield { name, data: JSON.parse(data) };
    }
  }
}

/* Answers and passages are untrusted text, so nothing here builds HTML from them. */

function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function cite(citation) {
  $("answer").append(make("sup", "", `[${citation.number}]`), " ");
  let object = $(`source-${citation.number}`);
  if (!object) {
    const name = placeOf(citation);
    object = make("li", `object ${PLACES[name].material}`);
    object.id = `source-${citation.number}`;
    object.dataset.place = name;
    object.append(
      make("h3", "", say(name)),
      make("p", "page", `[${citation.number}] ${readable(citation.document)}: ${citation.heading}`),
      make("p", "passage", oneLine(citation.passage)),
    );
    for (const english of object.querySelectorAll("p")) english.lang = "en";
    $("sources").append(object);
    if (citation.number === 1) lookAt(name);
  }
  underline(object.querySelector(".passage"), oneLine(citation.quote));
}

function oneLine(text) {
  return text.replace(/\s+/g, " ").trim();
}

function underline(paragraph, quote) {
  for (const node of paragraph.childNodes) {
    const start = node.nodeType === Node.TEXT_NODE ? node.data.indexOf(quote) : -1;
    if (start < 0) continue;
    const range = document.createRange();
    range.setStart(node, start);
    range.setEnd(node, start + quote.length);
    range.surroundContents(document.createElement("mark"));
    return;
  }
}

function finish({ status, support }) {
  if (status === "answered") {
    offerVisits();
    return;
  }
  if (status === "failed") {
    trouble("failed");
    return;
  }
  trouble("fog", { share: Math.round(support * 100) });
  lookAt(null);
  stage.classList.add("lost-in-fog");
}

/** With sources from several places, each of them can be visited. */
function offerVisits() {
  const objects = [...$("sources").children];
  if (new Set(objects.map((object) => object.dataset.place)).size < 2) return;
  for (const object of objects) {
    const button = make("button", "", say("visit"));
    button.type = "button";
    button.addEventListener("click", () => lookAt(object.dataset.place));
    object.append(button);
  }
}

function readable(name) {
  const words = name.replaceAll("-", " ");
  return words[0].toUpperCase() + words.slice(1);
}

/* The language. The links work on their own; here the page changes in place, while
   the mast lowers one signal flag and hoists the other. */

const rest = (duration) => new Promise((resolve) => setTimeout(resolve, still.matches ? 0 : duration));

$("flags").addEventListener("click", async (event) => {
  const link = event.target.closest("a");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  if (link.hreflang === document.documentElement.lang) return;
  try {
    const response = await fetch(link.href);
    if (!response.ok) throw new Error(`status ${response.status}`);
    const translated = new DOMParser().parseFromString(await response.text(), "text/html");
    await hoist(() => translate(translated));
    history.replaceState(null, "", link.href);
  } catch {
    location.assign(link.href);
  }
});

async function hoist(change) {
  const seen = looking;
  const foggy = stage.classList.contains("lost-in-fog");
  if (!foggy) lookAt("radio");
  await rest(1150);
  stage.classList.add("lowered");
  await rest(620);
  change();
  stage.classList.remove("lowered");
  await rest(1150);
  if (!foggy && looking === "radio") lookAt(seen);
}

/** Takes every marked text and label from the same page in the other language. */
function translate(page) {
  document.documentElement.lang = page.documentElement.lang;
  document.title = page.title;
  messages = JSON.parse(page.getElementById("messages").textContent);
  for (const element of document.querySelectorAll("[data-t]")) {
    const other = page.querySelector(`[data-t="${element.dataset.t}"]`);
    if (other.ariaLabel) element.ariaLabel = other.ariaLabel;
    else element.replaceChildren(...other.childNodes);
  }
  for (const link of $("flags").querySelectorAll("a")) {
    link.ariaCurrent = link.hreflang === page.documentElement.lang ? "true" : null;
  }
  for (const object of $("sources").children) {
    object.querySelector("h3").textContent = say(object.dataset.place);
    const visit = object.querySelector("button");
    if (visit) visit.textContent = say("visit");
  }
  showNotice();
  $("said").textContent = say("switched");
}

/* Ingested documents join the six chapters of the handbook. */

async function listIngested() {
  const response = await fetch("/v1/documents");
  if (!response.ok) return;
  for (const { name, bundled } of await response.json()) {
    if (!bundled) $("books").append(make("li", "ingested", readable(name)));
  }
}

listIngested();
