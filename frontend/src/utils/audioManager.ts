// Centralized Audio Manager
// Responsibilities:
// - unlock audio on first user gesture
// - prevent overlapping audio by reusing a single audio element
// - handle play() promise rejections
// - provide playSound(url), playElement(audio), stopCurrent(), isUnlocked()

type WindowWithLegacyAudioContext = Window & {
  AudioContext?: typeof AudioContext
  webkitAudioContext?: typeof AudioContext
}

type AudioChannel = 'default' | 'voice' | 'effects' | 'music'

const currentAudioByChannel = new Map<AudioChannel, HTMLAudioElement>()
let audioUnlocked = false
let hintElement: HTMLElement | null = null
let gestureAttached = false

const GESTURE_EVENTS: ReadonlyArray<keyof WindowEventMap> = [
  'pointerdown',
  'touchstart',
  'click',
  'keydown',
]

const createHint = () => {
  if (typeof document === 'undefined') return
  if (hintElement) return
  const el = document.createElement('div')
  el.className = 'audio-unlock-hint'
  el.textContent = 'Click anywhere to enable sound'
  const style = el.style
  style.position = 'fixed'
  style.left = '12px'
  style.bottom = '12px'
  style.zIndex = '2000'
  style.background = 'rgba(0,0,0,0.6)'
  style.color = '#fff'
  style.padding = '8px 12px'
  style.borderRadius = '8px'
  style.fontSize = '13px'
  style.cursor = 'pointer'
  style.userSelect = 'none'
  el.onclick = () => {
    void unlockAudio()
  }
  hintElement = el
  document.body.appendChild(el)
}

const removeHint = () => {
  if (!hintElement) return
  hintElement.remove()
  hintElement = null
}

const unlockAudio = async (): Promise<boolean> => {
  if (audioUnlocked) return true
  try {
    let unlocked = false

    // Try to resume WebAudio if available
    const audioWindow = window as WindowWithLegacyAudioContext
    const AudioCtx = audioWindow.AudioContext || audioWindow.webkitAudioContext
    if (AudioCtx) {
      try {
        const ctx = new AudioCtx()
        if (ctx.state === 'suspended') {
          await ctx.resume()
        }
        // create a tiny silent buffer and play to unlock
        const buffer = ctx.createBuffer(1, 1, ctx.sampleRate)
        const src = ctx.createBufferSource()
        src.buffer = buffer
        src.connect(ctx.destination)
        src.start(0)
        // stop immediately
        src.stop(0)
        unlocked = ctx.state === 'running'
      } catch {
        // ignore
      }
    }

    // As a fallback, create an Audio element and play a blank short data URI.
    // Only treat this as an unlock when play() actually resolves; marking it
    // unlocked after a rejected play was causing browsers with strict
    // autoplay policies to stay permanently silent.
    try {
      const silent = new Audio('data:audio/mp3;base64,//uQZAAAAAAAAAAAAAAAAAAAAAA==')
      const played = await silent.play().then(() => true).catch(() => false)
      if (played) unlocked = true
      silent.pause()
      silent.src = ''
    } catch {
      // ignore
    }

    if (!unlocked) {
      return false
    }

    audioUnlocked = true
    removeHint()
    detachGestureListeners()
    return true
  } catch {
    return false
  }
}

const handleGesture = () => {
  void unlockAudio()
}

const attachGestureListeners = () => {
  if (gestureAttached || typeof window === 'undefined') return
  gestureAttached = true
  GESTURE_EVENTS.forEach((ev) => window.addEventListener(ev, handleGesture, { passive: true }))
  createHint()
}

const detachGestureListeners = () => {
  if (!gestureAttached || typeof window === 'undefined') return
  gestureAttached = false
  GESTURE_EVENTS.forEach((ev) => window.removeEventListener(ev, handleGesture))
}

const pauseAudio = (audio: HTMLAudioElement) => {
  try {
    audio.pause()
    audio.currentTime = 0
  } catch {
    // ignore
  }
}

const getChannelAudio = (channel: AudioChannel): HTMLAudioElement | null =>
  currentAudioByChannel.get(channel) ?? null

const clearChannelAudio = (channel: AudioChannel, audio: HTMLAudioElement) => {
  if (currentAudioByChannel.get(channel) === audio) {
    currentAudioByChannel.delete(channel)
  }
}

const stopChannel = (channel: AudioChannel) => {
  const audio = getChannelAudio(channel)
  if (!audio) return
  pauseAudio(audio)
  currentAudioByChannel.delete(channel)
}

const stopCurrent = (channel?: AudioChannel) => {
  if (channel) {
    stopChannel(channel)
    return
  }
  Array.from(currentAudioByChannel.keys()).forEach((key) => stopChannel(key))
}

const playElement = async (
  audio: HTMLAudioElement,
  channel: AudioChannel = 'default',
): Promise<boolean> => {
  // Only one audio element may own a channel at a time. Separate channels
  // (voice, effects, music) can play together without cutting each other off.
  try {
    if (!audio) return false
    if (!audioUnlocked) {
      // ensure we attempt to unlock but queue behavior left to caller
      attachGestureListeners()
      await unlockAudio().catch(() => {})
      if (!audioUnlocked) return false
    }

    const current = getChannelAudio(channel)
    if (current && current !== audio) {
      pauseAudio(current)
    }
    currentAudioByChannel.set(channel, audio)
    audio.preload = 'auto'

    const clearCurrent = () => clearChannelAudio(channel, audio)
    audio.addEventListener('ended', clearCurrent, { once: true })
    audio.addEventListener('error', clearCurrent, { once: true })

    const playPromise = audio.play()
    if (playPromise && typeof playPromise.then === 'function') {
      return playPromise
        .then(() => true)
        .catch((err) => {
          clearCurrent()
          console.warn('Audio blocked or failed to play:', err)
          return false
        })
    }
    return true
  } catch (err) {
    console.warn('playElement error', err)
    return false
  }
}

const playSound = async (url: string, channel: AudioChannel = 'default'): Promise<boolean> => {
  try {
    if (!audioUnlocked) {
      attachGestureListeners()
      await unlockAudio().catch(() => {})
      if (!audioUnlocked) return false
    }

    let audio = getChannelAudio(channel)
    if (!audio) {
      audio = new Audio()
      audio.preload = 'auto'
      currentAudioByChannel.set(channel, audio)
    } else {
      pauseAudio(audio)
    }
    audio.src = url
    // ensure load is attempted
    try {
      audio.load()
    } catch {
      // ignore
    }
    const clearCurrent = () => clearChannelAudio(channel, audio as HTMLAudioElement)
    audio.addEventListener('ended', clearCurrent, { once: true })
    audio.addEventListener('error', clearCurrent, { once: true })
    const p = audio.play()
    if (p && typeof p.then === 'function') {
      return p.then(() => true).catch((err) => {
        clearCurrent()
        console.warn('Audio blocked or failed to play:', err)
        return false
      })
    }
    return true
  } catch (err) {
    console.warn('playSound error', err)
    return false
  }
}

const isUnlocked = () => audioUnlocked

const isPlaying = (channel?: AudioChannel) => {
  const audios = channel
    ? [getChannelAudio(channel)]
    : Array.from(currentAudioByChannel.values())
  return audios.some((audio) => Boolean(audio) && !audio?.paused)
}

const destroy = () => {
  stopCurrent()
  detachGestureListeners()
  removeHint()
}

export const AudioManager = {
  playSound,
  playElement,
  stopCurrent,
  attachGestureListeners,
  unlockAudio,
  isUnlocked,
  isPlaying,
  destroy,
}

export default AudioManager
