const $ = (id) => document.getElementById(id);
const form = $("ask");
const input = $("question");
let running = null;

form.addEventListener("submit", (event) => {
  event.preventDefault();
  ask(input.value.trim());
});

$("examples").addEventListener("click", (event) => {
  if (event.target.tagName !== "BUTTON") return;
  input.value = event.target.textContent;
  form.requestSubmit();
});

async function ask(question) {
  running?.abort();
  running = new AbortController();
  const { signal } = running;
  $("result").hidden = false;
  $("asked").textContent = question;
  $("sources").replaceChildren();
  $("meta").textContent = "";
  showMessage("Reading...");

  try {
    const response = await fetch("/v1/answers/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal,
    });
    if (!response.ok) {
      showMessage(describeFailure(response));
      return;
    }
    let finished = false;
    for await (const { name, data } of readEvents(response.body)) {
      if (name === "text") addText(data.text);
      if (name === "citation") addCitation(data);
      if (name === "done") {
        finished = true;
        finish(data);
      }
    }
    if (!finished) showMessage("The connection ended before the answer was complete.");
  } catch (error) {
    if (error.name !== "AbortError") showMessage("The service could not be reached. Try again.");
  }
}

function describeFailure(response) {
  if (response.status === 429) {
    return `Too many questions. Try again in ${response.headers.get("Retry-After")} seconds.`;
  }
  if (response.status === 422) return "A question needs between 3 and 300 characters.";
  return "Something went wrong on the server. Try again.";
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

// Answers and passages are untrusted text, so nothing here builds HTML from them.
function showMessage(message) {
  $("answer").className = "empty";
  $("answer").textContent = message;
}

function addText(text) {
  if ($("answer").className === "empty") {
    $("answer").className = "";
    $("answer").textContent = "";
  }
  $("answer").append(text);
}

function addCitation({ number, document: name, heading, quote, passage }) {
  const reference = document.createElement("sup");
  reference.textContent = `[${number}]`;
  $("answer").append(reference, " ");

  let source = $(`source-${number}`);
  if (!source) {
    source = document.createElement("li");
    source.id = `source-${number}`;
    const where = document.createElement("span");
    where.className = "where";
    where.textContent = `[${number}] ${readable(name)}, ${heading}`;
    const text = document.createElement("p");
    text.textContent = oneLine(passage);
    source.append(where, text);
    $("sources").append(source);
  }
  highlight(source.querySelector("p"), oneLine(quote));
}

function oneLine(text) {
  return text.replace(/\s+/g, " ").trim();
}

function highlight(paragraph, quote) {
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

function finish({ status, support, provider, message }) {
  if (status !== "answered") {
    $("sources").replaceChildren();
    showMessage(message);
  }
  const writer = provider === "local" ? "Quoted by the local provider" : "Written by Claude";
  const share = `Support ${Math.round(support * 100)}%, the share of the question found in one passage`;
  $("meta").textContent = status === "answered" ? `${writer}. ${share}.` : `${share}.`;
}

function readable(name) {
  const words = name.replaceAll("-", " ");
  return words[0].toUpperCase() + words.slice(1);
}

async function listDocuments() {
  const response = await fetch("/v1/documents");
  if (!response.ok) return;
  for (const { name, headings } of await response.json()) {
    const item = document.createElement("li");
    const topics = document.createElement("span");
    topics.textContent = headings
      .filter((heading) => heading !== readable(name))
      .slice(0, 8)
      .join(", ");
    item.append(readable(name), topics);
    $("documents").append(item);
  }
}

listDocuments();
