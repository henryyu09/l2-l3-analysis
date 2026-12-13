const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('replay', {
  ready: () => ipcRenderer.invoke('ready'),
  control: (action, value) => ipcRenderer.invoke('control', action, value),
  subscribe: callback => {
    const listener = (_, json) => callback(json)
    ipcRenderer.on('frame', listener)
    ipcRenderer.send('subscribe')
    return () => ipcRenderer.removeListener('frame', listener)
  },
})
