/* Shows notifications. Pages are not cached, so an update is live as soon as it is deployed. */
self.addEventListener("push", (event) => {
  const { title = "JARVIS", body = "" } = event.data ? event.data.json() : {}
  event.waitUntil(self.registration.showNotification(title, { body, icon: "/icon-192.png" }))
})
self.addEventListener("notificationclick", (event) => {
  event.notification.close()
  event.waitUntil(
    self.clients.matchAll({ type: "window" }).then((open) =>
      open.length ? open[0].focus() : self.clients.openWindow("/")),
  )
})
