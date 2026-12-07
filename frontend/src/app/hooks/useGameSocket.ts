import { useCallback, useEffect } from 'react'
import { socketManager } from '@/api/websocket/socketManager'
import { useAnnouncementStore } from '@/app/store/announcement.store'
import { useGameStore } from '@/app/store/game.store'
import { type VoiceMode, useVoiceModeStore } from '@/app/store/voiceMode.store'
import { REST_BASE_URL } from '@/config'
import { tenantHeaders } from '@/utils/tenant'
import { playAudioElementSafely } from '@/utils/audioEngine'
import {
  isWinnerSoundFlowActive,
  queueSpeakVoicePackClipOrText,
  type VoiceType,
} from '@/utils/speakText'

type GameStartedEvent = {
  type: 'game.started'
  calling_interval?: number
}

type NumberCalledEvent = {
  type: 'number.called'
  number: number
  called_numbers: number[]
}

type GameFinishedEvent = {
  type: 'game.finished'
}

type Winner = {
  id: number
  prize_type: string
  prize_amount: number
  ticket_number: number
  player_name: string | null
  won_at: string
}

type WinnerAnnouncedEvent = {
  type: 'winner.announced'
  winner: Winner
}

type WinnerBroadcastEvent = {
  type: 'winner'
  winner_id: string | number
  ticket_id: string | number
  prize_id: string | number
  winner_name: string
  prize_name: string
  timestamp: string
}

type AnnouncementEvent = {
  type: 'announcement'
  message: string
  timestamp: string
  game_id: string | number
  announcement_id?: number | string
  audio_url?: string | null
  audio_mime_type?: string | null
}

type VoiceModeUpdateEvent = {
  type: 'VOICE_MODE_UPDATE'
  voice_mode: VoiceMode
}

type VoiceSpeedUpdateEvent = {
  type: 'VOICE_SPEED_UPDATE'
  voice_speed: number
}

type VoiceEventSocketPayload = {
  type: 'voice_event'
  event: string
  audio_url: string
}

type EngineSocketEvent = GameStartedEvent | NumberCalledEvent | GameFinishedEvent | WinnerAnnouncedEvent

type GameStateResponse = {
  game: {
    id: string
    status: string
    calling_status: string
    calling_interval: number
    booking_status: string
  }
  called_numbers: number[]
  won_prizes: Array<{
    prize_type: string
    ticket_number: number
    player_name: string | null
  }>
}

const isNumberCalledEvent = (payload: unknown): payload is NumberCalledEvent => {
  if (!payload || typeof payload !== 'object') return false
  const event = payload as Record<string, unknown>
  return (
    event.type === 'number.called' &&
    Number.isInteger(event.number) &&
    Array.isArray(event.called_numbers)
  )
}

const isWinnerAnnouncedEvent = (payload: unknown): payload is WinnerAnnouncedEvent => {
  if (!payload || typeof payload !== 'object') return false
  const event = payload as Record<string, unknown>
  const winner = event.winner as Record<string, unknown> | undefined
  return (
    event.type === 'winner.announced' &&
    Boolean(winner) &&
    Number.isInteger(winner?.id) &&
    typeof winner?.prize_type === 'string'
  )
}

const isAnnouncementEvent = (payload: unknown): payload is AnnouncementEvent => {
  if (!payload || typeof payload !== 'object') return false
  const event = payload as Record<string, unknown>
  const hasGameId = typeof event.game_id === 'string' || typeof event.game_id === 'number'
  const hasValidAudioUrl =
    event.audio_url === undefined ||
    event.audio_url === null ||
    typeof event.audio_url === 'string'
  const hasValidAudioMime =
    event.audio_mime_type === undefined ||
    event.audio_mime_type === null ||
    typeof event.audio_mime_type === 'string'
  return (
    event.type === 'announcement' &&
    typeof event.message === 'string' &&
    typeof event.timestamp === 'string' &&
    hasGameId &&
    hasValidAudioUrl &&
    hasValidAudioMime
  )
}

const isWinnerBroadcastEvent = (payload: unknown): payload is WinnerBroadcastEvent => {
  if (!payload || typeof payload !== 'object') return false
  const event = payload as Record<string, unknown>
  return (
    event.type === 'winner' &&
    (typeof event.winner_id === 'string' || Number.isInteger(event.winner_id)) &&
    (typeof event.ticket_id === 'string' || Number.isInteger(event.ticket_id)) &&
    (typeof event.prize_id === 'string' || Number.isInteger(event.prize_id)) &&
    typeof event.winner_name === 'string' &&
    typeof event.prize_name === 'string' &&
    typeof event.timestamp === 'string'
  )
}

const isVoiceMode = (value: unknown): value is VoiceMode =>
  value === 'CLASSIC' ||
  value === 'FEMALE_SHOUT' ||
  value === 'FUNNY' ||
  value === 'CRAZY' ||
  value === 'MALE_DEEP' ||
  value === 'MALE_ENERGETIC' ||
  value === 'ROYAL_COMMANDER' ||
  value === 'SPORTS_COMMENTATOR' ||
  value === 'FUNNY_CARTOON' ||
  value === 'FUNNY_COMEDIC' ||
  value === 'FUNNY_CRAZY'

const isVoiceModeUpdateEvent = (payload: unknown): payload is VoiceModeUpdateEvent => {
  if (!payload || typeof payload !== 'object') return false
  const event = payload as Record<string, unknown>
  return event.type === 'VOICE_MODE_UPDATE' && isVoiceMode(event.voice_mode)
}

const isVoiceSpeedUpdateEvent = (payload: unknown): payload is VoiceSpeedUpdateEvent => {
  if (!payload || typeof payload !== 'object') return false
  const event = payload as Record<string, unknown>
  return event.type === 'VOICE_SPEED_UPDATE' && Number.isFinite(Number(event.voice_speed))
}

const isVoiceEventSocketPayload = (payload: unknown): payload is VoiceEventSocketPayload => {
  if (!payload || typeof payload !== 'object') return false
  const event = payload as Record<string, unknown>
  return (
    event.type === 'voice_event' &&
    typeof event.event === 'string' &&
    typeof event.audio_url === 'string' &&
    String(event.audio_url).trim().length > 0
  )
}

const GAME_START_FALLBACK_TEXT =
  'The game is about to start. Players get ready. Today is your lucky day.'
const GAME_END_FALLBACK_TEXT = 'The game has ended. Congratulations to all winners.'

// Known events are spoken from the player's selected voice pack. Server audio
// for these events uses a single default voice, so playing it would override
// the pack the admin selected.
const PACK_MANAGED_VOICE_EVENTS = new Set(['game_start', 'game_end', 'winner_prize'])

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

const normalizeBaseUrl = (value: string): string => String(value || '').replace(/\/+$/, '')
const toInteger = (value: string | number): number | null => {
  if (typeof value === 'number' && Number.isInteger(value)) return value
  const parsed = Number.parseInt(String(value), 10)
  return Number.isInteger(parsed) ? parsed : null
}

const resolveMediaAudioUrl = (value: string): string => {
  const raw = String(value || '').trim()
  if (!raw) return ''
  const runtimeOrigin = typeof window !== 'undefined' ? window.location.origin : ''
  const configuredBase = normalizeBaseUrl(REST_BASE_URL || '')
  const base = configuredBase || runtimeOrigin

  try {
    const resolved = new URL(raw, base || 'http://localhost')
    if (
      typeof window !== 'undefined' &&
      window.location.protocol === 'https:' &&
      resolved.protocol === 'http:' &&
      resolved.host === window.location.host
    ) {
      resolved.protocol = 'https:'
    }
    return resolved.toString()
  } catch {
    return raw
  }
}

export const useGameSocket = (
  gameId?: string,
  options: { lobbyFallback?: boolean } = {},
): void => {
  const lobbyFallback = Boolean(options.lobbyFallback)
  const applyBackendEvent = useGameStore((state) => state.applyBackendEvent)
  const replaceFromBackendState = useGameStore((state) => state.replaceFromBackendState)
  const enqueueWinnerAnnouncement = useGameStore((state) => state.enqueueWinnerAnnouncement)
  const addAnnouncement = useAnnouncementStore((state) => state.addAnnouncement)
  const setVoiceMode = useVoiceModeStore((state) => state.setMode)
  const setVoiceSpeed = useVoiceModeStore((state) => state.setSpeed)
  const addWinnerEvent = useCallback(
    (event: {
      id: string | number
      ticketId: string | number
      prizeName: string
      winnerName: string
      timestamp: string
    }) => {
      const winnerId = toInteger(event.id)
      const ticketId = String(event.ticketId)
      const ticketMatch = useGameStore
        .getState()
        .tickets.find((ticket) => String((ticket as { id?: string }).id ?? '') === ticketId) as
        | { ticket_number?: number }
        | undefined
      const resolvedTicketNumber =
        ticketMatch && Number.isInteger(ticketMatch.ticket_number) ? ticketMatch.ticket_number : null

      if (winnerId !== null && resolvedTicketNumber !== null && resolvedTicketNumber !== undefined) {
        applyBackendEvent({
          type: 'winner.announced',
          winner: {
            id: winnerId,
            prize_type: event.prizeName,
            prize_amount: 0,
            ticket_number: resolvedTicketNumber,
            player_name: event.winnerName.trim() || 'Player',
            won_at: event.timestamp,
          },
        })
      }

      const winnerAnnouncementId = `winner-${String(event.id)}`
      const storeState = useGameStore.getState()
      const alreadyQueued = storeState.winnerQueue.some((item) => item.id === winnerAnnouncementId)
      const alreadyKnownWinner =
        winnerId !== null && storeState.winners.some((winner) => winner.id === winnerId)
      if (!alreadyQueued && !alreadyKnownWinner) {
        enqueueWinnerAnnouncement({
          id: winnerAnnouncementId,
          winner_name: event.winnerName.trim() || 'Player',
          prize_name: event.prizeName.trim() || 'Prize',
          ticket_number: resolvedTicketNumber ?? null,
        })
      }
    },
    [applyBackendEvent, enqueueWinnerAnnouncement],
  )

  useEffect(() => {
    if (!gameId && !lobbyFallback) return
    let isActive = true
    let recoveryInFlight = false
    let activeVoiceAudio: HTMLAudioElement | null = null
    let activeVoiceCleanup: (() => void) | null = null
    const deferredVoiceListeners: Array<() => void> = []

    const stopActiveVoice = () => {
      if (activeVoiceAudio) {
        try {
          activeVoiceAudio.pause()
          activeVoiceAudio.currentTime = 0
        } catch {
          // ignore
        }
        activeVoiceAudio = null
      }
      if (activeVoiceCleanup) {
        const cleanup = activeVoiceCleanup
        activeVoiceCleanup = null
        cleanup()
      }
    }

    // Speak a pre-generated clip from the selected pack. If a winner flow is
    // already running, wait for it so the winner announcement is not cut off.
    const speakPackEvent = (eventName: string, fallbackText: string) => {
      const play = () => {
        if (!isActive) return
        const mode = useVoiceModeStore.getState().mode
        void queueSpeakVoicePackClipOrText(
          mode,
          eventName,
          fallbackText,
          resolveVoiceTypeForMode(mode),
          {
            rate: useVoiceModeStore.getState().speed,
            pitch: 1,
          },
        )
      }

      if (typeof window !== 'undefined' && isWinnerSoundFlowActive()) {
        const handler = () => play()
        window.addEventListener('winner-soundflow-ended', handler, { once: true })
        deferredVoiceListeners.push(() =>
          window.removeEventListener('winner-soundflow-ended', handler),
        )
        return
      }
      play()
    }

    const recoverState = async () => {
      if (!gameId || recoveryInFlight || !isActive) return
      recoveryInFlight = true
      try {
        const response = await fetch(`${REST_BASE_URL}/api/games/${gameId}/state/`, {
          credentials: 'include',
          headers: tenantHeaders(),
        })
        if (!response.ok || !isActive) return
        const payload = (await response.json()) as GameStateResponse
        if (!isActive) return
        // Reconnect recovery must replace local state from backend authority.
        replaceFromBackendState(payload)
      } catch {
        return
      } finally {
        recoveryInFlight = false
      }
    }

    if (gameId) {
      socketManager.connect(gameId)
    } else {
      socketManager.connectLobby()
    }

    const unsubs = [
      socketManager.subscribe('*', (event: unknown) => {
        console.log('RAW SOCKET:', event)
      }),
      socketManager.on('connect', () => {
        console.log('SOCKET CONNECTED')
      }),
      socketManager.subscribe('game.started', (event: unknown) => {
        applyBackendEvent(event as EngineSocketEvent)
        speakPackEvent('game_start', GAME_START_FALLBACK_TEXT)
      }),
      socketManager.subscribe('number.called', (event: unknown) => {
        if (!isNumberCalledEvent(event)) return
        applyBackendEvent(event)
      }),
      socketManager.subscribe('game.finished', (event: unknown) => {
        applyBackendEvent(event as EngineSocketEvent)
        speakPackEvent('game_end', GAME_END_FALLBACK_TEXT)
      }),
      socketManager.subscribe('winner.announced', (event: unknown) => {
        if (!isWinnerAnnouncedEvent(event)) return
        applyBackendEvent(event)
      }),
      socketManager.subscribe('winner', (event: unknown) => {
        if (!event || typeof event !== 'object' || (event as { type?: unknown }).type !== 'winner') return
        if (!isWinnerBroadcastEvent(event)) return
        console.log('WINNER EVENT RECEIVED:', event)
        addWinnerEvent({
          id: event.winner_id,
          ticketId: event.ticket_id,
          prizeName: event.prize_name,
          winnerName: event.winner_name,
          timestamp: event.timestamp,
        })
        // The winner sound flow is owned by LiveGame (drumroll -> pack speech
        // -> applause). Scheduling another voice here caused duplicate/racing
        // announcements.
      }),
      socketManager.subscribe('announcement', (event: unknown) => {
        if (!isAnnouncementEvent(event)) return
        const normalizedGameId = String(event.game_id).trim()
        if (!normalizedGameId) return
        const rawId = event.announcement_id
        const parsedId =
          typeof rawId === 'number' ? rawId : Number.parseInt(String(rawId ?? ''), 10)
        const numericId =
          Number.isInteger(parsedId) ? parsedId : Date.now() + Math.floor(Math.random() * 1000)
        addAnnouncement({
          id: Number(numericId),
          gameId: normalizedGameId,
          message: event.message,
          timestamp: event.timestamp,
          audioUrl: typeof event.audio_url === 'string' ? resolveMediaAudioUrl(event.audio_url) : undefined,
          audioMimeType: typeof event.audio_mime_type === 'string' ? event.audio_mime_type : undefined,
        })
      }),
      socketManager.subscribe('VOICE_MODE_UPDATE', (event: unknown) => {
        if (!isVoiceModeUpdateEvent(event)) return
        setVoiceMode(event.voice_mode)
      }),
      socketManager.subscribe('VOICE_SPEED_UPDATE', (event: unknown) => {
        if (!isVoiceSpeedUpdateEvent(event)) return
        setVoiceSpeed(Number(event.voice_speed))
      }),
      socketManager.subscribe('voice_event', (event: unknown) => {
        if (!isVoiceEventSocketPayload(event)) return
        const eventName = String(event.event || '').trim()

        // game_start/game_end are spoken from the local pack when the state
        // event arrives; winner_prize is spoken by LiveGame's winner flow.
        // Server audio for these uses one default voice, so ignore it.
        if (PACK_MANAGED_VOICE_EVENTS.has(eventName)) return

        const mediaUrl = resolveMediaAudioUrl(event.audio_url)
        if (!mediaUrl) return

        // End the previous voice item first, otherwise its "ended" event is
        // never emitted and useBingoCaller stays blocked forever.
        stopActiveVoice()

        const audio = new Audio(mediaUrl)
        audio.preload = 'auto'
        activeVoiceAudio = audio

        const clearActiveAudio = () => {
          if (activeVoiceAudio === audio) {
            activeVoiceAudio = null
          }
          if (activeVoiceCleanup === clearActiveAudio) {
            activeVoiceCleanup = null
          }
          try {
            window.dispatchEvent(
              new CustomEvent('voice-event-playback-ended', {
                detail: { event: eventName || 'voice_event' },
              }),
            )
          } catch {
            // ignore
          }
        }
        activeVoiceCleanup = clearActiveAudio
        audio.onended = clearActiveAudio
        audio.onerror = clearActiveAudio

        try {
          window.dispatchEvent(
            new CustomEvent('voice-event-playback-started', {
              detail: { event: eventName || 'voice_event' },
            }),
          )
        } catch {
          // ignore
        }

        void playAudioElementSafely(audio, 'voice').then((played) => {
          if (!played) {
            // Autoplay/HTTP failure does not fire `onerror`; without this the
            // caller would wait for an "ended" event that never arrives.
            clearActiveAudio()
          }
        })
      }),
      socketManager.on('reconnect', () => {
        void recoverState()
      }),
    ]
    console.log('Subscribed to winner events')

    return () => {
      isActive = false
      unsubs.forEach((unsubscribe) => unsubscribe())
      deferredVoiceListeners.forEach((removeListener) => removeListener())
      stopActiveVoice()
      socketManager.disconnect()
    }
  }, [
    gameId,
    lobbyFallback,
    applyBackendEvent,
    replaceFromBackendState,
    enqueueWinnerAnnouncement,
    addAnnouncement,
    addWinnerEvent,
    setVoiceMode,
    setVoiceSpeed,
  ])
}
