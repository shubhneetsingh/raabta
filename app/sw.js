"use strict";
// Runs on the phone when an alert arrives, even with the app closed.
self.addEventListener("install", () => self.skipWaiting()); // a new version is used at once
self.addEventListener("push", event => {
  let d = {};
  try { d = event.data.json(); } catch { /* show the general text */ }
  event.waitUntil((async () => {
    const open = (await self.clients.matchAll({type: "window"})).some(c => c.visibilityState === "visible");
    await self.registration.showNotification("RAABTA", {body: d.text || "Something needs you", tag: d.tag, icon: "/icon-192.png", badge: "/badge.png", silent: open && /^(end|project|hello)/.test(d.tag)});
  })());
});
self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    const [w] = await self.clients.matchAll({type: "window"});
    return w ? w.focus() : self.clients.openWindow("/");
  })());
});
