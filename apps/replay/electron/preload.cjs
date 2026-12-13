const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('replay', {
  status: () => ipcRenderer.invoke('status'),
  inventory: () => ipcRenderer.invoke('inventory'),
  load: day => ipcRenderer.invoke('load', day),
  cancel: () => ipcRenderer.invoke('cancel'),
  control: (action, value) => ipcRenderer.invoke('control', action, value),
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
