type WebkitAudioWindow = Window &
  typeof globalThis & {
    webkitAudioContext?: typeof AudioContext
  }

import { AudioManager } from './audioManager'

type AudioUnlockListener = (unlocked: boolean) => void
type AudioChannel = 'default' | 'voice' | 'effects' | 'music'
type QueuedAudioPlay = {
  audio: HTMLAudioElement
  channel: AudioChannel
  resolve: (played: boolean) => void
}

const GESTURE_EVENTS: ReadonlyArray<keyof WindowEventMap> = [
  'pointerdown',
  'touchstart',
  'click',
  'keydown',
]

let sharedAudioContext: AudioContext | null = null
let listenersAttached = false
let globalAudioUnlocked = false
const unlockListeners = new Set<AudioUnlockListener>()
const queuedAudioPlays: QueuedAudioPlay[] = []

const playAudioNow = async (audio: HTMLAudioElement): Promise<boolean> => {
  try {
    const playback = audio.play()
    if (playback && typeof playback.then === 'function') {
      await playback
    }
    return true
  } catch {
    return false
  }
}

const queueAudioPlayback = (
  audio: HTMLAudioElement,
  channel: AudioChannel = 'default',
): Promise<boolean> =>
  new Promise((resolve) => {
    queuedAudioPlays.push({ audio, channel, resolve })
  })

const flushQueuedAudioPlays = () => {
  if (!globalAudioUnlocked) return
  if (queuedAudioPlays.length === 0) return
  const pending = queuedAudioPlays.splice(0, queuedAudioPlays.length)
  // Play queued items in order, not all at once. Parallel playback was a
  // major source of overlapping/cut-off speech after an autoplay unlock.
  void (async () => {
    for (const { audio, channel, resolve } of pending) {
      await resumeGlobalAudioContext()
      const played = await AudioManager.playElement(audio, channel)
      resolve(played)
    }
  })()
}

const notifyUnlockListeners = () => {
  unlockListeners.forEach((listener) => {
    listener(globalAudioUnlocked)
  })
}

const setGlobalAudioUnlocked = (next: boolean) => {
  if (globalAudioUnlocked === next) return
  globalAudioUnlocked = next
  notifyUnlockListeners()
  if (next) {
    flushQueuedAudioPlays()
  }
}

const getAudioContextConstructor = (): typeof AudioContext | null => {
  if (typeof window === 'undefined') return null
  const typedWindow = window as WebkitAudioWindow
  return typedWindow.AudioContext ?? typedWindow.webkitAudioContext ?? null
}


export const isAudioUnlocked = (): boolean => globalAudioUnlocked

export const subscribeAudioUnlock = (listener: AudioUnlockListener): (() => void) => {
  unlockListeners.add(listener)
  listener(globalAudioUnlocked)
  return () => {
    unlockListeners.delete(listener)
  }
}

export const getGlobalAudioContext = (): AudioContext | null => {
  if (typeof window === 'undefined') return null
  if (sharedAudioContext) return sharedAudioContext
  const ContextCtor = getAudioContextConstructor()
  if (!ContextCtor) {
    setGlobalAudioUnlocked(true)
    return null
  }
  try {
    sharedAudioContext = new ContextCtor()
  } catch {
    sharedAudioContext = null
  }
  return sharedAudioContext
}

const detachUnlockListeners = () => {
  if (typeof window === 'undefined') return
  if (!listenersAttached) return
  GESTURE_EVENTS.forEach((eventName) => {
    window.removeEventListener(eventName, handleGestureUnlock)
  })
  listenersAttached = false
}

export const resumeGlobalAudioContext = async (): Promise<boolean> => {
  const context = getGlobalAudioContext()
  if (!context) {
    setGlobalAudioUnlocked(true)
    detachUnlockListeners()
    return true
  }
  if (context.state === 'running') {
    setGlobalAudioUnlocked(true)
    detachUnlockListeners()
    return true
  }
  try {
    await context.resume()
  } catch {
    return false
  }
  const stateAfterResume = context.state as AudioContextState
  const running = stateAfterResume === 'running'
  if (running) {
    setGlobalAudioUnlocked(true)
    detachUnlockListeners()
  }
  return running
}

export const unlockAudioFromUserGesture = async (): Promise<boolean> => {
  let contextResumed = false
  try {
    contextResumed = await resumeGlobalAudioContext()
  } catch {
    contextResumed = false
  }

  const managerUnlocked = await AudioManager.unlockAudio().catch(() => false)

  const unlocked = contextResumed || managerUnlocked || AudioManager.isUnlocked()
  if (unlocked) {
    setGlobalAudioUnlocked(true)
    detachUnlockListeners()
  }
  return unlocked
}

const handleGestureUnlock = () => {
  void unlockAudioFromUserGesture()
}

export const initGlobalAudioUnlock = (): void => {
  if (typeof window === 'undefined') return
  if (AudioManager.isUnlocked()) {
    setGlobalAudioUnlocked(true)
    detachUnlockListeners()
    return
  }
  if (listenersAttached || globalAudioUnlocked) return
  listenersAttached = true
  // keep existing handler for AudioContext-based unlocking
  GESTURE_EVENTS.forEach((eventName) => {
    window.addEventListener(eventName, handleGestureUnlock)
  })
  // also attach AudioManager gesture listeners and hint
  try {
    AudioManager.attachGestureListeners()
  } catch {
    /* ignore */
  }
  // Do not attempt an immediate resume here — creating/resuming an
  // AudioContext must occur after a user gesture to avoid browser
  // autoplay warnings. The gesture listeners added above will call
  // `unlockAudioFromUserGesture` when the user interacts.
}

export const playAudioElementSafely = async (
  audio: HTMLAudioElement,
  channel: AudioChannel = 'default',
): Promise<boolean> => {
  // Prefer centralized AudioManager for consistent playback behavior
  try {
    // ensure audio context resumed
    void resumeGlobalAudioContext()
    const played = await AudioManager.playElement(audio, channel)
    if (played) {
      setGlobalAudioUnlocked(true)
      return true
    }
    // AudioManager returns false (rather than throwing) when autoplay is
    // still blocked. Queue the element so it is not silently lost.
    if (!globalAudioUnlocked) {
      void resumeGlobalAudioContext()
      return queueAudioPlayback(audio, channel)
    }
    return false
  } catch {
    // fallback to legacy queue if AudioManager fails
    if (!globalAudioUnlocked) {
      void resumeGlobalAudioContext()
      return queueAudioPlayback(audio, channel)
    }
    const played = await playAudioNow(audio)
    if (!played && !globalAudioUnlocked) {
      return queueAudioPlayback(audio, channel)
    }
    return played
  }
}
