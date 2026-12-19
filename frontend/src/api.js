const API_BASE = '/api'

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      Accept: 'application/json',
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
  })

  const text = await response.text()
  let payload = {}

  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      throw new Error('The server returned an invalid response.')
    }
  }

  if (!response.ok) {
    throw new Error(
      payload.error || `Request failed with status ${response.status}.`,
    )
  }

  return payload
}

export function createTrip(data) {
  return request('/trips', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export function getTrip(tripId) {
  return request(`/trips/${encodeURIComponent(tripId)}`)
}

export function updateTrip(tripId, data) {
  return request(`/trips/${encodeURIComponent(tripId)}/updates`, {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export function getTripHistory(tripId) {
  return request(`/trips/${encodeURIComponent(tripId)}/history`)
}
