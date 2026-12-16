export const enqueuePresenceRequest = (queueRef, request) => {
  const result = queueRef.current.catch(() => null).then(request)
  queueRef.current = result.catch(() => null)
  return result
}
