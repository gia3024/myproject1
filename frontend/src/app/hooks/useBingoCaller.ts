import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useGameStore } from '@/app/store/game.store'
import { useVoiceModeStore, type VoiceMode } from '@/app/store/voiceMode.store'
import {
  initGlobalAudioUnlock,
  isAudioUnlocked,
  resumeGlobalAudioContext,
  subscribeAudioUnlock,
  unlockAudioFromUserGesture,
} from '@/utils/audioEngine'
import { getBingoCallText } from '@/utils/bingoCalls'
import {
  isWinnerSoundFlowActive,
  queueSpeakVoicePackClipOrText,
  stopSpeaking,
  type VoiceType,
} from '@/utils/speakText'
import { resolveSpeechConfig } from '@/voices/voiceRegistry'

type BingoCallerState = {
  announcement: string
  number: number | null
  audioUnlocked: boolean
  isAudioReady: boolean
  isSpeechSupported: boolean
  audioBlockedMessage: string | null
  unlockAudio: () => void
}

type UseBingoCallerOptions = {
  soundEnabled?: boolean
}

type PendingSpeechAnnouncement = {
  number: number
  text: string
  voiceMode: VoiceMode
}

const AUDIO_BLOCKED_TEXT =
  'Sound is blocked by your browser or system. Please unmute your browser and press Enable Sound.'

const resolveVoiceTypeForMode = (mode: VoiceMode): VoiceType => {
  if (mode === 'FEMALE_SHOUT') return 'female_shout'
  if (mode === 'FUNNY' || mode === 'FUNNY_CARTOON' || mode === 'FUNNY_COMEDIC' || mode === 'FUNNY_CRAZY') {
    return 'funny'
  }
  if (mode === 'SPORTS_COMMENTATOR') return 'savage'
  if (mode === 'ROYAL_COMMANDER') return 'dramatic'
  if (mode === 'CRAZY') return 'savage'
  if (mode === 'MALE_DEEP' || mode === 'MALE_ENERGETIC') return 'dramatic'
  return 'normal'
}

export const useBingoCaller = ({ soundEnabled = true }: UseBingoCallerOptions = {}): BingoCallerState => {
  const status = useGameStore((state) => state.status)
  const calledNumbers = useGameStore((state) => state.calledNumbers)
  const voiceMode = useVoiceModeStore((state) => state.mode)
  const voiceSpeed = useVoiceModeStore((state) => state.speed)
  const [announcement, setAnnouncement] = useState('')
  const [announcementNumber, setAnnouncementNumber] = useState<number | null>(null)
  const [audioUnlocked, setAudioUnlocked] = useState(isAudioUnlocked())
  const [isAudioReady, setIsAudioReady] = useState(isAudioUnlocked())
  const isSpeechSupported = typeof window !== 'undefined' && typeof Audio !== 'undefined'
  const [audioBlockedMessage, setAudioBlockedMessage] = useState<string | null>(null)

  const initializedRef = useRef(false)
  const previousCalledSetRef = useRef<Set<number>>(new Set())
  const clearTimerRef = useRef<number | null>(null)
  const pendingSpeechRef = useRef<PendingSpeechAnnouncement | null>(null)
  const voiceEventPlaybackActiveRef = useRef(false)

  useEffect(() => {
    initGlobalAudioUnlock()
    const unsubscribe = subscribeAudioUnlock((unlocked) => {
      setAudioUnlocked(unlocked)
      setIsAudioReady(unlocked)
      if (unlocked) {
        setAudioBlockedMessage(null)
      }
    })
    return () => {
      unsubscribe()
    }
  }, [])

  const speakAnnouncement = useCallback(
    async (calledNumber: number, text: string, mode: VoiceMode): Promise<boolean> => {
      if (!audioUnlocked) return false

      const resumed = await resumeGlobalAudioContext()
      if (!resumed || !isAudioUnlocked()) {
        setIsAudioReady(false)
        setAudioBlockedMessage(AUDIO_BLOCKED_TEXT)
        return false
      }

      const { speechText, rate, pitch } = resolveSpeechConfig(mode, calledNumber, text)
      const rateMultiplier =
        Number.isFinite(voiceSpeed) && voiceSpeed > 0 ? voiceSpeed : 1
      // Interrupt any stale previous number call so speech stays synchronized with the interval.
      stopSpeaking()
      const played = await queueSpeakVoicePackClipOrText(
        mode,
        `number_${calledNumber}`,
        speechText || text,
        resolveVoiceTypeForMode(mode),
        {
          rate: rate * rateMultiplier,
          pitch,
        },
      )
      if (!played) {
        setIsAudioReady(false)
        setAudioBlockedMessage(AUDIO_BLOCKED_TEXT)
        return false
      }

      setIsAudioReady(true)
      setAudioBlockedMessage(null)
      return true
    },
    [audioUnlocked, voiceSpeed],
  )

  useEffect(() => {
    if (typeof window === 'undefined') return

    const onVoiceEventPlaybackStarted = () => {
      voiceEventPlaybackActiveRef.current = true
    }
    const onVoiceEventPlaybackEnded = () => {
      voiceEventPlaybackActiveRef.current = false
      const pending = pendingSpeechRef.current
      pendingSpeechRef.current = null
      if (pending && audioUnlocked && soundEnabled) {
        void speakAnnouncement(pending.number, pending.text, pending.voiceMode)
      }
    }

    window.addEventListener('voice-event-playback-started', onVoiceEventPlaybackStarted)
    window.addEventListener('voice-event-playback-ended', onVoiceEventPlaybackEnded)
    return () => {
      window.removeEventListener('voice-event-playback-started', onVoiceEventPlaybackStarted)
      window.removeEventListener('voice-event-playback-ended', onVoiceEventPlaybackEnded)
    }
  }, [audioUnlocked, soundEnabled, speakAnnouncement])

  const unlockAudio = useCallback(() => {
    if (typeof window === 'undefined') return
    void (async () => {
      const unlocked = await unlockAudioFromUserGesture()
      setAudioUnlocked(unlocked)
      setIsAudioReady(unlocked)
      setAudioBlockedMessage(unlocked ? null : AUDIO_BLOCKED_TEXT)
    })()
  }, [])

  useEffect(() => {
    if (soundEnabled) return
    pendingSpeechRef.current = null
    stopSpeaking()
  }, [soundEnabled])

  useEffect(() => {
    if (!audioUnlocked) return
    if (!soundEnabled) return
    if (!pendingSpeechRef.current) return
    const pending = pendingSpeechRef.current
    pendingSpeechRef.current = null
    void speakAnnouncement(pending.number, pending.text, pending.voiceMode)
  }, [audioUnlocked, soundEnabled, speakAnnouncement])

  useEffect(() => {
    if (!initializedRef.current) {
      previousCalledSetRef.current = new Set(calledNumbers)
      initializedRef.current = true
      return
    }

    if (calledNumbers.length === 0) {
      previousCalledSetRef.current = new Set()
      return
    }

    if (status !== 'RUNNING') {
      previousCalledSetRef.current = new Set(calledNumbers)
      return
    }

    const previousSet = previousCalledSetRef.current
    let detectedNumber: number | null = null
    for (const number of calledNumbers) {
      if (!previousSet.has(number)) {
        detectedNumber = number
      }
    }
    previousCalledSetRef.current = new Set(calledNumbers)

    if (detectedNumber === null || !Number.isInteger(detectedNumber)) return
    const calledNumber = detectedNumber
    const text = getBingoCallText(calledNumber)
    if (!text) return

    // eslint-disable-next-line react-hooks/set-state-in-effect
    setAnnouncement(text)
    setAnnouncementNumber(calledNumber)

    if (!soundEnabled) {
      pendingSpeechRef.current = null
    } else if (!audioUnlocked) {
      pendingSpeechRef.current = { number: calledNumber, text, voiceMode }
    } else if (voiceEventPlaybackActiveRef.current) {
      pendingSpeechRef.current = { number: calledNumber, text, voiceMode }
    } else if (isWinnerSoundFlowActive()) {
      // If a winner sound flow is active, queue the call so it plays when the
      // winner flow completes. We attach a one-time listener to resume playback.
      pendingSpeechRef.current = { number: calledNumber, text, voiceMode }
      const handler = () => {
        const pending = pendingSpeechRef.current
        pendingSpeechRef.current = null
        if (pending) {
          void speakAnnouncement(pending.number, pending.text, pending.voiceMode)
        }
      }
      try {
        window.addEventListener('winner-soundflow-ended', handler, { once: true })
      } catch {
        // ignore
      }
    } else {
      void (async () => {
        const played = await speakAnnouncement(calledNumber, text, voiceMode)
        if (!played && !isAudioUnlocked()) {
          pendingSpeechRef.current = { number: calledNumber, text, voiceMode }
        }
      })()
    }

    if (clearTimerRef.current) {
      window.clearTimeout(clearTimerRef.current)
      clearTimerRef.current = null
    }
    clearTimerRef.current = window.setTimeout(() => {
      setAnnouncement('')
      setAnnouncementNumber(null)
    }, 3000)
  }, [audioUnlocked, calledNumbers, soundEnabled, speakAnnouncement, status, voiceMode])

  useEffect(() => {
    return () => {
      if (clearTimerRef.current) {
        window.clearTimeout(clearTimerRef.current)
      }
      stopSpeaking()
    }
  }, [])

  const displayAudioBlockedMessage = soundEnabled ? audioBlockedMessage : null

  return useMemo(
    () => ({
      announcement,
      number: announcementNumber,
      audioUnlocked,
      isAudioReady,
      isSpeechSupported,
      audioBlockedMessage: displayAudioBlockedMessage,
      unlockAudio,
    }),
    [
      announcement,
      announcementNumber,
      audioUnlocked,
      isAudioReady,
      isSpeechSupported,
      displayAudioBlockedMessage,
      unlockAudio,
    ],
  )
}
