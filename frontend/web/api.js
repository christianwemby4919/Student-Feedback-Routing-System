globalThis.project27Request = async (path, method, token, body) => {
  let response;
  try {
    const headers = {};
    if (token) headers.Authorization = 'Bearer ' + token;
    if (body) headers['Content-Type'] = 'application/json';
    response = await fetch('/api' + path, {
      method,
      headers,
      body: body || undefined,
      cache: 'no-store',
      signal: AbortSignal.timeout(12000)
    });
  } catch {
    return JSON.stringify({status: 0, data: {error: 'Connection unavailable. Try again.'}});
  }
  const data = await response.json().catch(() => ({error: 'The server returned an unreadable response.'}));
  return JSON.stringify({status: response.status, data});
};
