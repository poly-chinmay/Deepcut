// Loaded before anything is painted. Someone who has just signed in comes from a page that ended on one flat colour,
// so this page starts in the same one. alive.js opens it once there is something to see.
try {
  const ink = sessionStorage.getItem('deepcut.arrive')
  sessionStorage.removeItem('deepcut.arrive')
  if (/^[0-6]$/.test(ink)) document.documentElement.className = `arriving ink-${ink}`
} catch {}
