let unauthorizedHandler: (() => Promise<void>) | null = null
let handlingUnauthorized = false

export function registerUnauthorizedHandler(handler: () => Promise<void>) {
  unauthorizedHandler = handler
}

export async function handleUnauthorized() {
  if (handlingUnauthorized) return
  handlingUnauthorized = true
  try {
    if (unauthorizedHandler) {
      await unauthorizedHandler()
      return
    }
    if (!window.location.pathname.startsWith('/login')) {
      window.location.href = '/login'
    }
  } finally {
    handlingUnauthorized = false
  }
}
