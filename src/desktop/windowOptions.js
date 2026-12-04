'use strict'
function windowBackgroundColor(shouldUseDarkColors) { return shouldUseDarkColors ? '#16191A' : '#E9EAED' }
function shouldRemoveApplicationMenu({ isPackaged } = {}) { return isPackaged === true }
function createMainWindowOptions({ platform, preloadPath, iconPath, backgroundColor }) { const options = { show: false, width: 1280, height: 840, minWidth: 900, minHeight: 600, title: 'kkmail',
    backgroundColor, icon: iconPath, webPreferences: { preload: preloadPath, contextIsolation: true, nodeIntegration: false, sandbox: true, webviewTag: false, }, }
  if (platform === 'darwin') { options.titleBarStyle = 'hidden'
    options.trafficLightPosition = { x: 16, y: 13 } }
  return options }
function createInitialPasswordDialogOptions(password) {
  return {
    type: 'info',
    title: 'kkmail 初始登录密码',
    message: `初始登录密码：${password}`,
    detail: '登录后可在「设置 → 通用」中修改密码。',
  }
}
module.exports = { createMainWindowOptions, windowBackgroundColor, shouldRemoveApplicationMenu, createInitialPasswordDialogOptions }
