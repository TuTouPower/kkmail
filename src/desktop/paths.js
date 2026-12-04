const path = require('path')
const SIDECAR_NAME = 'kkmail-backend'
function sidecarFileName(platform) { return platform === 'win32' ? `${SIDECAR_NAME}.exe` : SIDECAR_NAME }
function sidecarPath(resourcesPath, platform) { if (!resourcesPath) return ''
  return path.join(resourcesPath, 'backend', sidecarFileName(platform)) }
function frontendDistPath(resourcesPath) { if (!resourcesPath) return ''
  return path.join(resourcesPath, 'frontend', 'dist') }
function isAllowedExternalUrl(target) { try { const u = new URL(target)
    if (u.username || u.password) return false
    return u.protocol === 'https:' || u.protocol === 'mailto:' } catch { return false } }
function isLocalAppUrl(target, origin) { try { const u = new URL(target)
    if (u.username || u.password) return false
    return u.origin === origin } catch { return false } }
function resolveAppOrigin(appOrigin) { return typeof appOrigin === 'function' ? appOrigin() : appOrigin }
function createExternalWindowHandler(openExternal, appOrigin) { return ({ url }) => { if (isLocalAppUrl(url, resolveAppOrigin(appOrigin))) return { action: 'allow' }
    if (!isAllowedExternalUrl(url)) return { action: 'deny' }
    openExternal(url)
    return { action: 'deny' } } }
function createNavigationGuardHandler(openExternal, appOrigin) { return (event, target) => { if (isLocalAppUrl(target, resolveAppOrigin(appOrigin))) return
    event.preventDefault()
    if (isAllowedExternalUrl(target)) openExternal(target) } }
function attachContentGuards(contents, openExternal, appOrigin) { contents.setWindowOpenHandler(createExternalWindowHandler(openExternal, appOrigin))
  const navigationGuard = createNavigationGuardHandler(openExternal, appOrigin)
  contents.on('will-navigate', navigationGuard)
  contents.on('will-redirect', navigationGuard)
  return navigationGuard }
module.exports = { SIDECAR_NAME, sidecarFileName, sidecarPath, frontendDistPath, isAllowedExternalUrl, isLocalAppUrl, createExternalWindowHandler, createNavigationGuardHandler, attachContentGuards }
