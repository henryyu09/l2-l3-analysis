const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('replay', {
  status: () => ipcRenderer.invoke('status'),
  inventory: () => ipcRenderer.invoke('inventory'),
  cache: () => ipcRenderer.invoke('cache'),
  gaps: () => ipcRenderer.invoke('gaps'),
  load: day => ipcRenderer.invoke('load', day),
  cancel: () => ipcRenderer.invoke('cancel'),
  cacheJob: (action, day) => ipcRenderer.invoke('cacheJob', action, day),
  pickBundle: () => ipcRenderer.invoke('pickBundle'),
  importDays: days => ipcRenderer.invoke('importDays', days),
  importReport: () => ipcRenderer.invoke('importReport'),
  slice: (day, format, request) => ipcRenderer.invoke('slice', day, format, request),
  prints: () => ipcRenderer.invoke('prints'),
  overlay: day => ipcRenderer.invoke('overlay', day),
  control: (action, value) => ipcRenderer.invoke('control', action, value),
  screenshot: name => ipcRenderer.invoke('screenshot', name),
  save: (name, content) => ipcRenderer.invoke('save', name, content),
  copy: text => ipcRenderer.invoke('copy', text),
  subscribe: callback => {
    const listener = (_, json) => callback(json)
    ipcRenderer.on('frame', listener)
    ipcRenderer.send('subscribe')
    return () => {
      ipcRenderer.removeListener('frame', listener)
      ipcRenderer.send('unsubscribe')
    }
  },
})
