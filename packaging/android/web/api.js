const base = window.SmartFinanceNative.getApiBase();

export async function api(path, { query = {}, method = 'GET', body, rawBody, responseType, key, signal } = {}) {
  const url = new URL(base + path);
  const voice = path.startsWith('/voice/');
  if (voice && !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
    throw new Error('Voice requires a local Smart Finance server.');
  }
  for (const [name, value] of Object.entries(query)) {
    if (value !== '' && value != null) url.searchParams.set(name, value);
  }
  let response;
  try {
    response = await fetch(url, {
      method, signal,
      ...(voice && { redirect: 'error', cache: 'no-store' }),
      headers: {
        'X-SmartFinance-Session': window.SmartFinanceNative.getSessionToken(),
        ...(rawBody !== undefined ? { 'Content-Type': rawBody.type }
          : body !== undefined && { 'Content-Type': 'application/json' }),
        ...(key && { 'Idempotency-Key': key }),
      },
      body: rawBody ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('Could not reach Smart Finance. Reopen the Android app and try again.');
  }
  if (response.status === 204) return null;
  if (response.ok && responseType === 'blob') return response.blob();
  const result = await response.json();
  if (!response.ok) {
    const { message, fields, code } = result.error || {};
    const details = fields?.map(({ field, message: issue }) => field.replaceAll('_', ' ') + ' · ' + issue).join('. ');
    throw Object.assign(new Error(details || message || 'The request failed.'), { code });
  }
  return result;
}
