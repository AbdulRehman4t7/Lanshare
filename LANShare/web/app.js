(() => {
  const $ = (id) => document.getElementById(id);
  const fileInput = $('fileInput');
  const folderInput = $('folderInput');
  const dropZone = $('dropZone');
  const selectedFilesEl = $('selectedFiles');
  const createLinkButton = $('createLinkButton');
  const sharePanel = $('sharePanel');
  const shareLink = $('shareLink');
  const sendFilesButton = $('sendFilesButton');
  const joinInput = $('joinInput');
  const joinButton = $('joinButton');
  const receivedFilesEl = $('receivedFiles');
  const sendStatus = $('sendStatus');
  const receiveStatus = $('receiveStatus');
  const toast = $('toast');
  const historyKey = 'lanshare-web-history-v1';
  const CHUNK_SIZE = 32 * 1024;
  const CHUNKS_PER_BATCH = 32;

  let files = [];
  let peer = null;
  let connection = null;
  let hostId = null;
  let directoryHandle = null;
  let activeReceive = null;
  let receiveQueue = Promise.resolve();
  let toastTimer = null;
  const waiters = new Map();

  function showPage(name) {
    for (const page of document.querySelectorAll('.page')) page.classList.toggle('active', page.id === `${name}Page`);
    for (const button of document.querySelectorAll('.nav-button')) {
      const active = button.dataset.page === name;
      button.classList.toggle('active', active);
      if (active) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    }
  }

  for (const button of document.querySelectorAll('.nav-button')) button.addEventListener('click', () => showPage(button.dataset.page));

  function getHistory() {
    try { return JSON.parse(localStorage.getItem(historyKey) || '[]'); }
    catch { return []; }
  }

  function renderHistory() {
    const list = $('historyList');
    const entries = getHistory();
    if (!entries.length) {
      list.innerHTML = '<p class="muted">Completed transfers in this browser will appear here.</p>';
      return;
    }
    list.replaceChildren(...entries.map((entry) => {
      const row = document.createElement('div');
      row.className = 'history-entry';
      const name = document.createElement('strong'); name.textContent = entry.name;
      const direction = document.createElement('span'); direction.className = 'history-direction'; direction.textContent = entry.direction;
      const details = document.createElement('small'); details.textContent = `${formatBytes(entry.size)} · ${new Date(entry.time).toLocaleString()}`;
      row.append(name, direction, details);
      return row;
    }));
  }

  function recordHistory(direction, name, size) {
    const entries = getHistory();
    entries.unshift({ direction, name, size, time: new Date().toISOString() });
    try { localStorage.setItem(historyKey, JSON.stringify(entries.slice(0, 100))); } catch { /* History is optional. */ }
    renderHistory();
  }

  function logActivity(id, message) {
    const log = $(id);
    const line = document.createElement('div');
    line.className = 'activity-line';
    const time = document.createElement('span');
    time.className = 'activity-time';
    time.textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    line.append(time, document.createTextNode(message));
    const empty = log.querySelector('.muted');
    if (empty) log.replaceChildren();
    log.prepend(line);
    while (log.children.length > 30) log.lastElementChild.remove();
  }

  $('clearHistoryButton').addEventListener('click', () => {
    try { localStorage.removeItem(historyKey); } catch { /* History is optional. */ }
    renderHistory();
  });

  const formatBytes = (bytes) => {
    if (!Number.isFinite(bytes) || bytes < 0) return '0 B';
    if (bytes < 1024) return `${bytes} B`;
    const units = ['KB', 'MB', 'GB', 'TB'];
    let size = bytes / 1024;
    let unit = 0;
    while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1; }
    return `${size.toFixed(size >= 100 ? 0 : 1)} ${units[unit]}`;
  };

  function setStatus(element, message, state = '') {
    element.className = `status-line${state ? ` ${state}` : ''}`;
    element.querySelector('span:last-child').textContent = message;
  }

  function notify(message) {
    toast.textContent = message;
    toast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove('show'), 2600);
  }

  function makeFileIcon() {
    const wrapper = document.createElement('span');
    wrapper.className = 'file-type';
    wrapper.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 2.5h6l4 4v11H5zM11 2.5v4h4M7.5 11h5M7.5 14h5"/></svg>';
    return wrapper;
  }

  function fileRow(file, { removable = false, downloadUrl = null, downloadName = file.name, saved = false } = {}) {
    const row = document.createElement('div');
    row.className = 'file-row';
    row.append(makeFileIcon());
    if (removable) {
      const select = document.createElement('input');
      select.type = 'checkbox';
      select.className = 'file-select';
      select.setAttribute('aria-label', `Select ${file.name}`);
      select.dataset.fileIndex = String(files.indexOf(file));
      select.addEventListener('change', updateFileSummary);
      row.append(select);
    }
    const info = document.createElement('div');
    info.className = 'file-info';
    const name = document.createElement('div');
    name.className = 'file-name';
    name.textContent = file.name;
    name.title = file.name;
    const meta = document.createElement('div');
    meta.className = 'file-meta';
    meta.textContent = saved ? `${formatBytes(file.size)} · saved to selected folder` : formatBytes(file.size);
    info.append(name, meta);
    row.append(info);
    if (downloadUrl) {
      const download = document.createElement('a');
      download.className = 'download-file';
      download.href = downloadUrl;
      download.download = downloadName;
      download.textContent = 'Download';
      row.append(download);
    }
    if (removable) {
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'remove-file';
      remove.setAttribute('aria-label', `Remove ${file.name}`);
      remove.textContent = '×';
      remove.addEventListener('click', () => { files = files.filter((item) => item !== file); renderSelectedFiles(); });
      row.append(remove);
    }
    return row;
  }

  function updateFileSummary() {
    const total = files.reduce((sum, file) => sum + file.size, 0);
    $('fileSummary').textContent = files.length ? `${files.length} file${files.length === 1 ? '' : 's'} · ${formatBytes(total)}` : 'Nothing selected yet';
    $('removeSelectedButton').disabled = !selectedFilesEl.querySelector('.file-select:checked');
    $('clearFilesButton').disabled = files.length === 0;
  }

  function renderSelectedFiles() {
    selectedFilesEl.replaceChildren(...files.map((file) => fileRow(file, { removable: true })));
    updateFileSummary();
    createLinkButton.disabled = files.length === 0 || Boolean(peer);
    sendFilesButton.disabled = files.length === 0 || !connection?.open;
  }

  function addFiles(list) {
    const incoming = Array.from(list || []);
    for (const file of incoming) {
      const path = file.webkitRelativePath || file.name;
      if (!files.some((existing) => (existing.webkitRelativePath || existing.name) === path && existing.size === file.size && existing.lastModified === file.lastModified)) files.push(file);
    }
    renderSelectedFiles();
    if (files.length) setStatus(sendStatus, `${files.length} file${files.length === 1 ? '' : 's'} ready · ${formatBytes(files.reduce((sum, file) => sum + file.size, 0))}`, 'active');
  }

  fileInput.addEventListener('change', (event) => addFiles(event.target.files));
  folderInput.addEventListener('change', (event) => addFiles(event.target.files));
  $('browseFilesButton').addEventListener('click', () => fileInput.click());
  $('browseFolderButton').addEventListener('click', () => folderInput.click());
  $('textDataButton').addEventListener('click', () => {
    const text = window.prompt('Enter the text or data to send:');
    if (text === null) return;
    addFiles([new File([text], 'text-data.txt', { type: 'text/plain' })]);
  });
  $('removeSelectedButton').addEventListener('click', () => {
    const selected = new Set(Array.from(selectedFilesEl.querySelectorAll('.file-select:checked'), (input) => Number(input.dataset.fileIndex)));
    files = files.filter((_file, index) => !selected.has(index));
    renderSelectedFiles();
  });
  $('clearFilesButton').addEventListener('click', () => { files = []; renderSelectedFiles(); setStatus(sendStatus, 'Nothing selected yet'); });
  dropZone.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); fileInput.click(); }
  });
  for (const eventName of ['dragenter', 'dragover']) dropZone.addEventListener(eventName, (event) => { event.preventDefault(); dropZone.classList.add('dragover'); });
  for (const eventName of ['dragleave', 'drop']) dropZone.addEventListener(eventName, (event) => { event.preventDefault(); dropZone.classList.remove('dragover'); });
  dropZone.addEventListener('drop', (event) => addFiles(event.dataTransfer.files));

  function checkPeerLibrary() {
    if (window.Peer) return true;
    setStatus(sendStatus, 'Could not load the connection library. Check your internet and reload.', 'error');
    setStatus(receiveStatus, 'Could not load the connection library. Check your internet and reload.', 'error');
    return false;
  }

  function makePeer() {
    return new window.Peer(undefined, {
      debug: 1,
      config: { iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] },
    });
  }

  function peerErrorMessage(error) {
    if (error?.type === 'peer-unavailable') return 'That share is no longer open. Ask the sender for a new link.';
    if (error?.type === 'network' || error?.type === 'socket-error' || error?.type === 'server-error') return 'Could not reach the connection service. Check your internet and try again.';
    if (error?.type === 'unavailable-id') return 'This share link is already in use. Ask the sender to create a new one.';
    return error?.message || 'The connection could not be made. Try again on another network.';
  }

  function setupConnection(conn, side) {
    if (side === 'sender' && connection && connection.open) {
      conn.close();
      notify('This share already has a connected receiver.');
      return;
    }
    connection = conn;
    conn.on('open', () => {
      if (side === 'sender') {
        setStatus(sendStatus, 'Receiver connected · ready to send', 'success');
        logActivity('sendLog', 'Receiver connected and ready.');
        sendFilesButton.classList.remove('hidden');
        sendFilesButton.disabled = files.length === 0;
        conn.send({ type: 'hello', app: 'LANShare' });
      } else {
        setStatus(receiveStatus, 'Connected · waiting for the sender to start', 'success');
        logActivity('receiveLog', 'Connected to the sender.');
        joinButton.textContent = 'Connected';
        joinButton.disabled = true;
      }
    });
    conn.on('data', (message) => {
      if (side === 'receiver') {
        receiveQueue = receiveQueue.then(() => handleReceiverMessage(message)).catch((error) => {
          setStatus(receiveStatus, `Transfer error: ${error.message}`, 'error');
          try { conn.send({ type: 'error', message: error.message }); } catch {}
        });
      } else {
        handleSenderMessage(message);
      }
    });
    conn.on('close', () => {
      connection = null;
      for (const [key, waiter] of waiters) {
        clearTimeout(waiter.timer);
        waiter.reject(new Error('The other browser disconnected.'));
        waiters.delete(key);
      }
      if (side === 'sender') {
        sendFilesButton.disabled = true;
        sendFilesButton.classList.add('hidden');
        logActivity('sendLog', 'Receiver disconnected.');
        setStatus(sendStatus, 'Receiver disconnected. The share link is still active.', 'active');
      } else {
        joinButton.disabled = false;
        joinButton.textContent = 'Reconnect';
        logActivity('receiveLog', 'Sender disconnected.');
        setStatus(receiveStatus, 'Sender disconnected. Ask them to reopen the share.', 'error');
      }
    });
    conn.on('error', (error) => notify(peerErrorMessage(error)));
  }

  function showProgress(kind, label, percent) {
    const receive = kind === 'receive';
    const wrap = $(receive ? 'receiveProgressWrap' : 'sendProgressWrap');
    const title = $(receive ? 'receiveProgressLabel' : 'sendProgressLabel');
    const value = $(receive ? 'receiveProgressValue' : 'sendProgressValue');
    const bar = $(receive ? 'receiveProgress' : 'sendProgress');
    wrap.classList.remove('hidden');
    title.textContent = label;
    value.textContent = `${Math.max(0, Math.min(100, Math.round(percent)))}%`;
    bar.style.width = `${Math.max(0, Math.min(100, percent))}%`;
  }

  function waitFor(type, id, batch) {
    const key = `${type}:${id}:${batch ?? ''}`;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { waiters.delete(key); reject(new Error('The receiver stopped responding.')); }, 120000);
      waiters.set(key, { resolve, reject, timer });
    });
  }

  function resolveWaiter(type, id, batch, data) {
    const key = `${type}:${id}:${batch ?? ''}`;
    const waiter = waiters.get(key);
    if (!waiter) return;
    clearTimeout(waiter.timer);
    waiters.delete(key);
    if (data.type === 'error') waiter.reject(new Error(data.message || 'The receiver reported an error.'));
    else waiter.resolve(data);
  }

  function handleSenderMessage(message) {
    if (!message || typeof message !== 'object') return;
    if (message.type === 'ready' || message.type === 'ack' || message.type === 'file-done') {
      resolveWaiter(message.type, message.id, message.batch, message);
    } else if (message.type === 'error') {
      notify(message.message || 'The receiver reported an error.');
      setStatus(sendStatus, message.message || 'Receiver could not save the file.', 'error');
    }
  }

  function sanitizeName(name) {
    const cleaned = String(name || 'shared-file').replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').replace(/^\.+$/, 'file').trim();
    return cleaned || 'shared-file';
  }

  function safeRelativePath(value) {
    return String(value || 'shared-file').split(/[\\/]+/).filter((part) => part && part !== '.' && part !== '..').map(sanitizeName);
  }

  async function uniqueName(handle, requested) {
    const safe = sanitizeName(requested);
    const dot = safe.lastIndexOf('.');
    const base = dot > 0 ? safe.slice(0, dot) : safe;
    const ext = dot > 0 ? safe.slice(dot) : '';
    let candidate = safe;
    let suffix = 1;
    while (true) {
      try { await handle.getFileHandle(candidate); candidate = `${base} (${suffix++})${ext}`; }
      catch (error) { if (error.name === 'NotFoundError') return candidate; throw error; }
    }
  }

  async function handleReceiverMessage(message) {
    if (!message || typeof message !== 'object') return;
    if (message.type === 'hello') {
      setStatus(receiveStatus, 'Connected · waiting for the sender to start', 'success');
      return;
    }
    if (message.type === 'file-start') {
      if (activeReceive) throw new Error('A file transfer is already in progress.');
      const pathParts = safeRelativePath(message.path || message.name);
      const fileName = pathParts[pathParts.length - 1] || 'shared-file';
      const displayName = pathParts.join('/');
      let writable = null;
      if (directoryHandle) {
        let destinationDirectory = directoryHandle;
        for (const directory of pathParts.slice(0, -1)) destinationDirectory = await destinationDirectory.getDirectoryHandle(directory, { create: true });
        const destination = await uniqueName(destinationDirectory, fileName);
        const fileHandle = await destinationDirectory.getFileHandle(destination, { create: true });
        writable = await fileHandle.createWritable();
        message.name = destination;
      }
      activeReceive = { id: message.id, name: writable ? message.name : fileName, displayName, size: message.size, mime: message.mime || 'application/octet-stream', writable, parts: [], received: 0 };
      showProgress('receive', `Receiving ${activeReceive.displayName}`, 0);
      setStatus(receiveStatus, `Receiving ${activeReceive.displayName}`, 'active');
      logActivity('receiveLog', `Receiving ${activeReceive.displayName} (${formatBytes(activeReceive.size)}).`);
      connection.send({ type: 'ready', id: activeReceive.id });
      return;
    }
    if (message.type === 'chunk') {
      if (!activeReceive || activeReceive.id !== message.id) throw new Error('Received a file chunk outside an active transfer.');
      let bytes;
      if (message.chunk instanceof ArrayBuffer) bytes = new Uint8Array(message.chunk);
      else if (ArrayBuffer.isView(message.chunk)) bytes = new Uint8Array(message.chunk.buffer, message.chunk.byteOffset, message.chunk.byteLength);
      else if (message.chunk instanceof Blob) bytes = new Uint8Array(await message.chunk.arrayBuffer());
      else throw new Error('The browser sent an unsupported file chunk.');
      if (activeReceive.writable) await activeReceive.writable.write(bytes);
      else activeReceive.parts.push(bytes);
      activeReceive.received += bytes.byteLength;
      showProgress('receive', `Receiving ${activeReceive.displayName} · ${formatBytes(activeReceive.received)} of ${formatBytes(activeReceive.size)}`, activeReceive.size ? activeReceive.received / activeReceive.size * 100 : 100);
      return;
    }
    if (message.type === 'batch-end') {
      if (!activeReceive || activeReceive.id !== message.id) throw new Error('Transfer acknowledgement did not match the active file.');
      connection.send({ type: 'ack', id: message.id, batch: message.batch });
      return;
    }
    if (message.type === 'file-end') {
      if (!activeReceive || activeReceive.id !== message.id) throw new Error('The file transfer ended unexpectedly.');
      const received = activeReceive;
      if (received.writable) {
        await received.writable.close();
        receivedFilesEl.querySelector('.muted')?.remove();
        receivedFilesEl.append(fileRow({ name: received.displayName, size: received.size }, { saved: true }));
      } else {
        const blob = new Blob(received.parts, { type: received.mime });
        const url = URL.createObjectURL(blob);
        receivedFilesEl.querySelector('.muted')?.remove();
        receivedFilesEl.append(fileRow({ name: received.displayName, size: received.size }, { downloadUrl: url, downloadName: received.name }));
      }
      activeReceive = null;
      connection.send({ type: 'file-done', id: message.id });
      showProgress('receive', 'File received', 100);
      setStatus(receiveStatus, 'File received successfully', 'success');
      logActivity('receiveLog', `Received ${received.displayName} (${formatBytes(received.size)}).`);
      recordHistory('Received', received.displayName, received.size);
      return;
    }
    if (message.type === 'transfer-complete') {
      setStatus(receiveStatus, 'All files received successfully', 'success');
      logActivity('receiveLog', 'Transfer completed successfully.');
      notify('Transfer complete.');
    }
  }

  function connectToShare(codeOrLink) {
    if (!checkPeerLibrary()) return;
    if (peer) { notify('A connection is already active in this tab.'); return; }
    const value = String(codeOrLink || '').trim();
    let id = value;
    try {
      if (/^https?:\/\//i.test(value)) {
        const parsed = new URL(value);
        id = parsed.searchParams.get('join') || parsed.hash.replace(/^#/, '');
      }
    } catch { /* Treat it as a peer code. */ }
    if (!/^[a-zA-Z0-9][a-zA-Z0-9_-]{2,127}$/.test(id)) {
      setStatus(receiveStatus, 'Paste a valid LANShare link or share code.', 'error');
      return;
    }
    hostId = id;
    joinInput.value = id;
    joinButton.disabled = true;
    joinButton.textContent = 'Connecting…';
    setStatus(receiveStatus, 'Finding the sender…', 'active');
    peer = makePeer();
    peer.on('open', () => {
      const conn = peer.connect(hostId, { reliable: true, serialization: 'binary', metadata: { app: 'LANShare' } });
      setupConnection(conn, 'receiver');
    });
    peer.on('error', (error) => {
      const message = peerErrorMessage(error);
      setStatus(receiveStatus, message, 'error');
      logActivity('receiveLog', message);
      joinButton.disabled = false;
      joinButton.textContent = 'Reconnect';
      if (peer && !connection) { peer.destroy(); peer = null; }
    });
  }

  joinButton.addEventListener('click', () => connectToShare(joinInput.value));
  joinInput.addEventListener('keydown', (event) => { if (event.key === 'Enter') connectToShare(joinInput.value); });

  createLinkButton.addEventListener('click', () => {
    if (!files.length || !checkPeerLibrary()) return;
    createLinkButton.disabled = true;
    createLinkButton.querySelector('span').textContent = 'Creating your link…';
    setStatus(sendStatus, 'Connecting to the share service…', 'active');
    logActivity('sendLog', 'Creating a private share link.');
    peer = makePeer();
    peer.on('open', (id) => {
      hostId = id;
      const url = new URL(location.href);
      url.search = '';
      url.hash = '';
      url.searchParams.set('join', id);
      shareLink.value = url.toString();
      sharePanel.classList.remove('hidden');
      sendFilesButton.classList.remove('hidden');
      $('endSessionButton').classList.remove('hidden');
      createLinkButton.querySelector('span').textContent = 'Share link created';
      setStatus(sendStatus, 'Link ready · waiting for a receiver', 'success');
      logActivity('sendLog', 'Share link created. Send it to the receiver.');
      renderSelectedFiles();
    });
    peer.on('connection', (conn) => setupConnection(conn, 'sender'));
    peer.on('error', (error) => {
      setStatus(sendStatus, peerErrorMessage(error), 'error');
      if (peer && !hostId) { peer.destroy(); peer = null; }
      createLinkButton.disabled = false;
      createLinkButton.querySelector('span').textContent = 'Try creating a link again';
    });
  });

  $('copyLinkButton').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(shareLink.value); notify('Share link copied.'); }
    catch { shareLink.focus(); shareLink.select(); document.execCommand('copy'); notify('Share link copied.'); }
  });

  $('endSessionButton').addEventListener('click', () => {
    if (peer) peer.destroy();
    peer = null; connection = null; hostId = null;
    sharePanel.classList.add('hidden');
    sendFilesButton.classList.add('hidden');
    $('endSessionButton').classList.add('hidden');
    createLinkButton.disabled = files.length === 0;
    createLinkButton.querySelector('span').textContent = 'Create a share link';
    setStatus(sendStatus, 'Share session ended', 'active');
    notify('Share session ended.');
  });

  sendFilesButton.addEventListener('click', async () => {
    if (!connection?.open || files.length === 0) return;
    sendFilesButton.disabled = true;
    const batchWaiters = [];
    try {
      const totalBytes = files.reduce((sum, file) => sum + file.size, 0);
      let overallSent = 0;
      for (const file of files) {
        const id = crypto.randomUUID();
        const ready = waitFor('ready', id);
        connection.send({ type: 'file-start', id, name: file.name, path: file.webkitRelativePath || file.name, size: file.size, mime: file.type || 'application/octet-stream' });
        await ready;
        const chunks = Math.ceil(file.size / CHUNK_SIZE);
        let batch = 0;
        for (let index = 0; index < chunks; index += 1) {
          const start = index * CHUNK_SIZE;
          const buffer = await file.slice(start, Math.min(file.size, start + CHUNK_SIZE)).arrayBuffer();
          connection.send({ type: 'chunk', id, index, chunk: buffer });
          const isBatchEnd = (index + 1) % CHUNKS_PER_BATCH === 0 || index === chunks - 1;
          if (isBatchEnd) {
            const ack = waitFor('ack', id, batch);
            connection.send({ type: 'batch-end', id, batch });
            batchWaiters.push(ack);
            await ack;
            batchWaiters.pop();
            batch += 1;
          }
          overallSent += buffer.byteLength;
          showProgress('send', `Sending ${file.name} · ${formatBytes(overallSent)} of ${formatBytes(totalBytes)}`, totalBytes ? overallSent / totalBytes * 100 : 100);
        }
        const done = waitFor('file-done', id);
        connection.send({ type: 'file-end', id });
        await done;
        logActivity('sendLog', `Sent ${file.webkitRelativePath || file.name} (${formatBytes(file.size)}).`);
        recordHistory('Sent', file.webkitRelativePath || file.name, file.size);
      }
      connection.send({ type: 'transfer-complete' });
      showProgress('send', 'Transfer complete', 100);
      setStatus(sendStatus, 'All selected files sent', 'success');
      logActivity('sendLog', 'Transfer completed successfully.');
      notify('Files sent successfully.');
    } catch (error) {
      for (const pending of batchWaiters) pending.catch(() => {});
      setStatus(sendStatus, error.message || 'The transfer could not finish.', 'error');
    } finally {
      sendFilesButton.disabled = !connection?.open || files.length === 0;
    }
  });

  $('chooseFolderButton').addEventListener('click', async () => {
    if (!window.showDirectoryPicker) {
      $('folderStatus').textContent = 'Folder saving is not supported';
      $('folderHint').textContent = 'Files will download through your browser instead';
      $('chooseFolderButton').classList.add('hidden');
      return;
    }
    try {
      directoryHandle = await window.showDirectoryPicker({ mode: 'readwrite' });
      $('folderStatus').textContent = `Saving to ${directoryHandle.name}`;
      $('folderHint').textContent = 'Files will be written directly to this folder';
      $('chooseFolderButton').textContent = 'Change';
      notify('Save folder selected.');
    } catch (error) {
      if (error.name !== 'AbortError') notify('Could not access that folder.');
    }
  });

  const initialJoin = new URLSearchParams(location.search).get('join');
  renderHistory();
  if (initialJoin) {
    showPage('receiver');
    joinInput.value = initialJoin;
    setStatus(receiveStatus, 'Share link found · connect when ready', 'active');
    connectToShare(initialJoin);
  }
  if (!window.showDirectoryPicker) {
    $('folderHint').textContent = 'Files will download through your browser';
    $('chooseFolderButton').textContent = 'Not available';
  }
})();
