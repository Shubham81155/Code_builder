const $ = (id) => document.getElementById(id);

const MODES = {
  html: 'htmlmixed', htm: 'htmlmixed', xml: 'xml', svg: 'xml', css: 'css',
  js: 'javascript', mjs: 'javascript', jsx: 'javascript', ts: 'text/typescript',
  json: 'application/json', py: 'python', md: 'markdown',
};

let project = null; // { name, files, preview }
let openPath = null;
let building = null; // name of the project being built
let docs = new Map(); // path -> { doc, saved }, keeps unsaved edits when switching files

const editor = CodeMirror($('editor'), {
  theme: 'material-darker',
  lineNumbers: true,
  matchBrackets: true,
  autoCloseBrackets: true,
  indentUnit: 2,
  readOnly: true,
  extraKeys: { Tab: (cm) => cm.execCommand(cm.somethingSelected() ? 'indentMore' : 'insertSoftTab'), 'Shift-Tab': 'indentLess', Esc: () => $('save').focus() },
});

function setStatus(message, kind = '') {
  $('status').textContent = message;
  $('status').dataset.kind = kind;
}

async function request(url, method = 'GET', body) {
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: body && { 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach Code Builder. Is it still running in the terminal?");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : 'That request was not accepted.');
  }
  return data;
}

// Show failures in the status bar instead of losing them in the console.
const handled = (action) => async (...args) => {
  try {
    return await action(...args);
  } catch (error) {
    setStatus(error.message, 'error');
  }
};

const fileUrl = (name, path) => `/api/projects/${name}/file?path=${encodeURIComponent(path)}`;
const isDirty = (entry) => Boolean(entry) && !entry.doc.isClean(entry.saved);
const hasUnsaved = () => [...docs.values()].some(isDirty);
const mayDiscard = () => !hasUnsaved() || confirm('You have unsaved changes in this project. Discard them?');

function render() {
  const isBuildingThis = Boolean(project) && building === project.name;
  $('files').replaceChildren(...(project?.files ?? []).map((path) => {
    const button = document.createElement('button');
    button.textContent = (isDirty(docs.get(path)) ? '● ' : '') + path;
    if (path === openPath) button.setAttribute('aria-current', 'true');
    button.onclick = () => openFile(path);
    const item = document.createElement('li');
    item.append(button);
    return item;
  }));
  const dirty = isDirty(docs.get(openPath));
  $('filename').textContent = openPath ? openPath + (dirty ? ' (unsaved)' : '') : 'No file open';
  $('save').disabled = !dirty || isBuildingThis;
  editor.setOption('readOnly', !openPath || isBuildingThis);
  $('build').hidden = Boolean(building);
  $('stop').hidden = !building;
}

function showPreview() {
  const url = project?.preview;
  $('preview').hidden = !url;
  $('no-preview').hidden = Boolean(url);
  $('no-preview').textContent = project?.files.length
    ? 'This project has no HTML page to preview.' : 'Nothing to preview yet.';
  $('refresh').disabled = !url;
  $('open-preview').hidden = !url;
  if (url) {
    $('open-preview').href = url;
    $('preview').src = url; // assigning the same address reloads it
  }
}

const openFile = handled(async (path) => {
  const owner = project;
  if (!docs.has(path)) {
    const { content } = await request(fileUrl(owner.name, path));
    if (project !== owner) return; // another project was opened meanwhile
    if (!docs.has(path)) {
      const doc = CodeMirror.Doc(content, MODES[path.split('.').pop().toLowerCase()] ?? null);
      docs.set(path, { doc, saved: doc.changeGeneration() });
    }
  }
  openPath = path;
  editor.swapDoc(docs.get(path).doc);
  render();
});

async function openProject(name) {
  const loaded = await request(`/api/projects/${name}`);
  project = loaded;
  docs = new Map();
  openPath = null;
  editor.swapDoc(CodeMirror.Doc(''));
  $('projects').value = name;
  render();
  showPreview();
  const first = loaded.preview ? decodeURI(new URL(loaded.preview).pathname.slice(1)) : loaded.files[0];
  if (first) await openFile(first);
}

async function loadProjects() {
  const names = await request('/api/projects');
  $('projects').replaceChildren(...names.map((name) => new Option(name, name)));
  if (!names.length) $('projects').append(new Option('No projects yet', ''));
  $('projects').disabled = !names.length;
  if (project) $('projects').value = project.name;
  return names;
}

const save = handled(async () => {
  const entry = docs.get(openPath);
  if (!isDirty(entry) || building === project.name) return;
  const path = openPath;
  const owner = project;
  const generation = entry.doc.changeGeneration(true);
  await request(fileUrl(owner.name, path), 'PUT', { content: entry.doc.getValue() });
  entry.saved = generation; // anything typed during the save still counts as unsaved
  if (!building) setStatus(`Saved ${path}`, 'done');
  render();
  if (project === owner) showPreview();
});

async function followBuild(state) {
  building = state.project;
  render();
  let step = state.step;
  let failures = 0;
  while (state.status === 'running') {
    setStatus(state.message, 'running');
    await new Promise((resolve) => setTimeout(resolve, 1000));
    try {
      state = await request('/api/build');
      failures = 0;
    } catch (error) {
      if (++failures < 5) continue;
      building = null;
      render();
      throw error;
    }
    if (state.step !== step && project?.name === building) {
      step = state.step;
      const files = (await request(`/api/projects/${building}`).catch(() => null))?.files;
      if (files && project.name === building) {
        project.files = files;
        render();
      }
    }
  }
  const built = building;
  building = null;
  if (project?.name === built) await openProject(built);
  render();
  setStatus(state.message, state.status);
}

$('build-form').onsubmit = handled(async (event) => {
  event.preventDefault();
  if (building) return;
  const prompt = $('prompt').value.trim();
  if (!prompt) {
    $('prompt').focus();
    throw new Error('Describe what you want to build first.');
  }
  if (!mayDiscard()) return;
  $('build').disabled = true;
  try {
    const state = await request('/api/build', 'POST', { prompt });
    $('prompt').value = '';
    building = state.project;
    await loadProjects();
    await openProject(state.project);
    await followBuild(state);
  } finally {
    $('build').disabled = false;
  }
});

$('stop').onclick = handled(() => request('/api/build/stop', 'POST'));
$('save').onclick = save;
$('refresh').onclick = showPreview;
$('projects').onchange = handled(async (event) => {
  const name = event.target.value;
  if (!mayDiscard()) {
    event.target.value = project.name;
    return;
  }
  await openProject(name);
});

editor.on('change', render);
addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault();
    save();
  }
});
addEventListener('beforeunload', (event) => {
  if (hasUnsaved()) event.preventDefault();
});

handled(async () => {
  const [names, state] = await Promise.all([loadProjects(), request('/api/build')]);
  const running = state.status === 'running';
  if (running) building = state.project;
  if (running || names.length) await openProject(running ? state.project : names[0]);
  render();
  if (running) await followBuild(state);
})();
