import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import TambolaTicketCard from '@/components/common/TambolaTicketCard'
import TambolaTicketGrid from '@/components/common/TambolaTicketGrid'
import AnnouncementBanner from '@/components/common/AnnouncementBanner'
import Leaderboard, { type LeaderboardEntry } from '@/components/common/Leaderboard'
import WinnerPopup from '@/components/common/WinnerPopup'
import { fetchCurrentPublicGame } from '@/api/rest/games'
import { fetchGameTickets } from '@/api/rest/tickets'
import {
  fetchGameState,
  fetchGameSummary,
  fetchPrizes,
  fetchWinners,
  type PublicGameSummary,
  type PublicPrize,
  type PublicWinner,
} from '@/api/rest/gamePublic'
import { socketManager } from '@/api/websocket/socketManager'
import { useGameSocket } from '@/app/hooks/useGameSocket'
import { useBingoCaller } from '@/app/hooks/useBingoCaller'
import { useGameStore } from '@/app/store/game.store'
import { type VoiceMode, useVoiceModeStore } from '@/app/store/voiceMode.store'
import type { PublicGame } from '@/types/backend/game'
import type { PlayerTicket } from '@/types/backend/ticket'
import {
  formatThemeLabel,
  getActiveTheme,
  isAdminThemeActive,
  setAdminTheme,
  subscribeThemeChange,
  toggleTheme,
} from '@/utils/theme'
import { formatDateTimeInIST } from '@/utils/dateTime'
import { playWinnerSoundFlow } from '@/utils/speakText'
import type { VoiceType } from '@/utils/soundManager'
import { preloadVoicePack } from '@/utils/voicePackManager'
import './LiveGame.css'

const PRIZE_LABEL_MAP: Record<string, string> = {
  FIRST_HOUSE: 'First Full House',
  SECOND_HOUSE: 'Second Full House',
  THIRD_HOUSE: 'Third Full House',
  FULL_SHEET: 'Full Sheet Bonus',
  FULL_SHEET_BONUS: 'Full Sheet Bonus',
  HALF_SHEET: 'Half Sheet Bonus',
  HALF_SHEET_BONUS: 'Half Sheet Bonus',
  TOP_LINE: 'Top Line',
  MIDDLE_LINE: 'Middle Line',
  BOTTOM_LINE: 'Bottom Line',
  BOX: 'Box Bonus',
  CORNER: 'Corner',
  STAR: 'Star',
  EARLY_5: 'Early 5',
  QUICK_6: 'Quick 6',
  QUICK_7: 'Quick 7',
}

type GameRecreatedSocketPayload = {
  old_game_id?: string
  new_game_id?: string
  reason?: string
}

// Winner broadcasts may carry either the stored prize type (FIRST_HOUSE) or the
// human label (First Full House). Map both to the canonical token used by the
// PRIZE_LABEL_MAP and the voice-pack clip keys.
const PRIZE_TYPE_ALIASES: Record<string, string> = {
  FIRST_FULL_HOUSE: 'FIRST_HOUSE',
  SECOND_FULL_HOUSE: 'SECOND_HOUSE',
  THIRD_FULL_HOUSE: 'THIRD_HOUSE',
  FULL_SHEET_BONUS: 'FULL_SHEET',
  HALF_SHEET_BONUS: 'HALF_SHEET',
  BOX_BONUS: 'BOX',
}

const normalizePrizeType = (value: string | null | undefined): string => {
  const normalized = String(value ?? '')
    .trim()
    .toUpperCase()
    .replace(/[\s-]+/g, '_')
  return PRIZE_TYPE_ALIASES[normalized] ?? normalized
}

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

const dedupeWinners = (winners: Array<PublicWinner>) => {
  const seenRows = new Set<string>()
  const seenSheetPrizes = new Set<string>()
  const deduped: PublicWinner[] = []

  winners.forEach((winner) => {
    const normalizedPrize = normalizePrizeType(winner.prize_type)
    const normalizedPlayer = String(winner.player_name ?? '').trim().toLowerCase()
    const rowKey = `${normalizedPrize}:${winner.ticket_number}:${normalizedPlayer}`

    if (normalizedPrize === 'HALF_SHEET' || normalizedPrize === 'FULL_SHEET') {
      if (seenSheetPrizes.has(normalizedPrize)) return
      seenSheetPrizes.add(normalizedPrize)
    } else if (seenRows.has(rowKey)) {
      return
    } else {
      seenRows.add(rowKey)
    }

    deduped.push({
      ...winner,
      prize_type: normalizedPrize || winner.prize_type,
    })
  })

  return deduped
}

const areLeaderboardEntriesEqual = (
  previous: LeaderboardEntry[],
  next: LeaderboardEntry[],
): boolean => {
  if (previous === next) return true
  if (previous.length !== next.length) return false
  for (let index = 0; index < previous.length; index += 1) {
    const left = previous[index]
    const right = next[index]
    if (!right) return false
    if (
      left.user_id !== right.user_id ||
      left.username !== right.username ||
      left.total_marked !== right.total_marked ||
      left.remaining_for_full_house !== right.remaining_for_full_house ||
      left.remaining_for_half_seat !== right.remaining_for_half_seat
    ) {
      return false
    }
  }
  return true
}

const LiveTicketGrid = memo(
  function LiveTicketGrid({
    tickets,
    bookingClosed,
  }: {
    tickets: PlayerTicket[]
    bookingClosed: boolean
  }) {
    if (tickets.length === 0) {
      return <div className="live-empty">No tickets available.</div>
    }

    return (
      <TambolaTicketGrid className="live-ticket-list">
        {tickets.map((ticket) => (
          <TambolaTicketCard
            key={ticket.ticket_number}
            ticket={ticket}
            variant="player"
            bookingClosed={bookingClosed}
          />
        ))}
      </TambolaTicketGrid>
    )
  },
  (previous, next) =>
    previous.tickets === next.tickets &&
    previous.bookingClosed === next.bookingClosed,
)

const LiveGame = () => {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  // Optional: mark owned tickets without exposing other players (phone passed via URL).
  const playerPhone = searchParams.get('playerPhone') ?? undefined
  const [games, setGames] = useState<PublicGame[]>([])
  const [selectedGameId, setSelectedGameId] = useState('')
  const [summary, setSummary] = useState<PublicGameSummary | null>(null)
  const [tickets, setTickets] = useState<PlayerTicket[]>([])
  const [prizes, setPrizes] = useState<PublicPrize[]>([])
  const [historyWinners, setHistoryWinners] = useState<PublicWinner[]>([])
  const [leaderboard, setLeaderboard] = useState<LeaderboardEntry[]>([])
  const [winnerPopup, setWinnerPopup] = useState<{
    visible: boolean
    winnerName: string
    prizeType: string
  }>({
    visible: false,
    winnerName: '',
    prizeType: '',
  })
  const [isNumberUiFrozen, setIsNumberUiFrozen] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [gameUpdatedBanner, setGameUpdatedBanner] = useState('')
  const [soundEnabled, setSoundEnabled] = useState<boolean>(() => {
    if (typeof window === 'undefined') return true
    return window.localStorage.getItem('housie_player_sound_enabled') !== '0'
  })
  const [theme, setTheme] = useState(getActiveTheme())
  const [isThemeLocked, setIsThemeLocked] = useState(isAdminThemeActive())
  const currentGameIdRef = useRef<string>('')
  const loadRequestRef = useRef(0)
  const ticketRefreshRequestRef = useRef(0)
  const currentNumberRef = useRef<number | null>(null)
  const calledNumbersRef = useRef<number[]>([])
  const winnerFreezeTimerRef = useRef<ReturnType<typeof window.setTimeout> | null>(null)
  const announcedWinnerKeysRef = useRef<Set<string>>(new Set())
  const winnerQueueProcessingRef = useRef(false)
  const frozenDisplayRef = useRef<{
    currentNumber: number | null
    calledNumbers: number[]
  }>({
    currentNumber: null,
    calledNumbers: [],
  })

  const handleThemeToggle = () => {
    if (isThemeLocked) return
    setTheme(toggleTheme())
  }

  const {
    gameId: storeGameId,
    status: liveStatus,
    currentNumber,
    calledNumbers,
    tickets: liveTickets,
    winners: liveWinners,
    lockedPrizeTypes,
    replaceFromBackendState,
    setTicketsFromBackend,
    clearWinnerQueue,
    winnerQueue,
    dismissWinnerAnnouncement,
    setActiveTheme,
  } = useGameStore((state) => state)
  const {
    announcement: bingoAnnouncement,
    audioBlockedMessage,
    audioUnlocked,
    unlockAudio,
  } = useBingoCaller({ soundEnabled })
  const voiceMode = useVoiceModeStore((state) => state.mode)

  useEffect(() => {
    return subscribeThemeChange(({ theme: updatedTheme, isLocked }) => {
      setTheme(updatedTheme)
      setIsThemeLocked(isLocked)
    })
  }, [])

  useEffect(() => {
    if (!gameUpdatedBanner) return
    const timer = window.setTimeout(() => setGameUpdatedBanner(''), 5000)
    return () => window.clearTimeout(timer)
  }, [gameUpdatedBanner])

  useEffect(() => {
    currentNumberRef.current = currentNumber
    calledNumbersRef.current = calledNumbers
  }, [calledNumbers, currentNumber])

  useEffect(() => {
    return () => {
      if (winnerFreezeTimerRef.current) {
        window.clearTimeout(winnerFreezeTimerRef.current)
        winnerFreezeTimerRef.current = null
      }
    }
  }, [])

  useGameSocket(selectedGameId || undefined)

  useEffect(() => {
    // Download the selected pack in the background. Number calls use the
    // already-cached clip, so gameplay never waits for ElevenLabs.
    void preloadVoicePack(voiceMode)
  }, [voiceMode])

  useEffect(() => {
    if (typeof window === 'undefined') return
    window.localStorage.setItem('housie_player_sound_enabled', soundEnabled ? '1' : '0')
  }, [soundEnabled])

  const handleToggleSound = useCallback(() => {
    setSoundEnabled((previous) => {
      const next = !previous
      if (next) {
        void unlockAudio()
      }
      return next
    })
  }, [unlockAudio])

  const handleWinnerAnnouncement = useCallback(async (winnerName: string, prizeType: string) => {
    const normalizedWinnerName = winnerName.trim() || 'Player'
    const normalizedPrizeType = prizeType.trim() || 'Prize'
    const prizeLabel = PRIZE_LABEL_MAP[normalizePrizeType(normalizedPrizeType)] ?? normalizedPrizeType
    const announcement = `Congratulations players. ${prizeLabel} prize has been won.`
    const normalizedPrizeKey = normalizePrizeType(normalizedPrizeType) || 'GENERIC'
    const soundPromise = playWinnerSoundFlow(
      announcement,
      resolveVoiceTypeForMode(voiceMode),
      {
        mode: voiceMode,
        clipKey: `winner_${normalizedPrizeKey}`,
      },
    ).catch(() => undefined)

    if (winnerFreezeTimerRef.current) {
      window.clearTimeout(winnerFreezeTimerRef.current)
      winnerFreezeTimerRef.current = null
    }

    frozenDisplayRef.current = {
      currentNumber: currentNumberRef.current,
      calledNumbers: calledNumbersRef.current,
    }
    setIsNumberUiFrozen(true)
    setWinnerPopup({
      visible: true,
      winnerName: normalizedWinnerName,
      prizeType: normalizedPrizeType,
    })

    await new Promise<void>((resolve) => {
      winnerFreezeTimerRef.current = window.setTimeout(() => {
        setIsNumberUiFrozen(false)
        setWinnerPopup((previous) => ({ ...previous, visible: false }))
        winnerFreezeTimerRef.current = null
        resolve()
      }, 3000)
    })

    await soundPromise
  }, [voiceMode])

  const hydrateCurrentGame = useCallback(async () => {
    try {
      const currentGame = await fetchCurrentPublicGame()
      if (!currentGame) {
        setGames([])
        setSelectedGameId('')
        return
      }
      if (currentGame.active_theme) {
        setAdminTheme(currentGame.active_theme)
      }
      setActiveTheme(currentGame.active_theme ?? null)
      // Public side should only ever see the backend-active game.
      setGames([currentGame])
      setSelectedGameId(currentGame.id)
    } catch {
      setError('Unable to load game list.')
    }
  }, [setActiveTheme])

  useEffect(() => {
    void hydrateCurrentGame()
  }, [hydrateCurrentGame])

  const loadGameData = useCallback(async (gameId: string) => {
    const requestId = loadRequestRef.current + 1
    loadRequestRef.current = requestId
    setLoading(true)
    setError('')
    try {
      const [summaryData, stateData, prizesData, ticketsData, winnersData] = await Promise.all([
        fetchGameSummary(gameId),
        fetchGameState(gameId),
        fetchPrizes(gameId),
        fetchGameTickets(gameId, playerPhone),
        fetchWinners(gameId),
      ])
      if (loadRequestRef.current !== requestId) return
      if (currentGameIdRef.current !== gameId) return

      setSummary(summaryData)
      setPrizes(prizesData)
      replaceFromBackendState(stateData)
      setTicketsFromBackend(gameId, ticketsData)
      setTickets(ticketsData)
      setHistoryWinners(dedupeWinners(winnersData))
    } catch {
      if (loadRequestRef.current !== requestId) return
      if (currentGameIdRef.current !== gameId) return
      setError('Unable to load live game state.')
    } finally {
      const staleRequest =
        loadRequestRef.current !== requestId || currentGameIdRef.current !== gameId
      if (!staleRequest) {
        setLoading(false)
      }
    }
  }, [playerPhone, replaceFromBackendState, setTicketsFromBackend])

  const refreshTicketsForGame = useCallback(
    async (gameId: string) => {
      const requestId = ticketRefreshRequestRef.current + 1
      ticketRefreshRequestRef.current = requestId
      try {
        const latestTickets = await fetchGameTickets(gameId, playerPhone)
        if (ticketRefreshRequestRef.current !== requestId) return
        if (currentGameIdRef.current !== gameId) return
        setTicketsFromBackend(gameId, latestTickets)
        setTickets(latestTickets)
      } catch {
        return
      }
    },
    [playerPhone, setTicketsFromBackend],
  )

  useEffect(() => {
    currentGameIdRef.current = selectedGameId
    loadRequestRef.current += 1
    ticketRefreshRequestRef.current += 1

    if (!selectedGameId) {
      winnerQueueProcessingRef.current = false
      announcedWinnerKeysRef.current.clear()
      setTickets([])
      setHistoryWinners([])
      setLeaderboard([])
      setWinnerPopup({ visible: false, winnerName: '', prizeType: '' })
      setIsNumberUiFrozen(false)
      setSummary(null)
      setPrizes([])
      setLoading(false)
      return
    }

    setTickets([])
    setHistoryWinners([])
    setLeaderboard([])
    announcedWinnerKeysRef.current.clear()
    winnerQueueProcessingRef.current = false
    setWinnerPopup({ visible: false, winnerName: '', prizeType: '' })
    setIsNumberUiFrozen(false)
    setTicketsFromBackend(selectedGameId, [])
    clearWinnerQueue()
    void loadGameData(selectedGameId)
  }, [clearWinnerQueue, loadGameData, selectedGameId, setTicketsFromBackend])

  useEffect(() => {
    const unsubNewGame = socketManager.subscribe('new_game_created', async (event: unknown) => {
      const incoming = event as {
        data?: Partial<PublicGame> & { id?: string; name?: string }
        game_id?: string
        name?: string
        active_theme?: PublicGame['active_theme']
      }
      const payload = incoming.data
      const nextGameId =
        typeof payload?.id === 'string' ? payload.id : typeof incoming.game_id === 'string' ? incoming.game_id : ''
      if (!nextGameId) return

      const nextGame: PublicGame = {
        id: nextGameId,
        name: String(payload?.name ?? incoming.name ?? 'Tambola Game'),
        date: String(payload?.date ?? new Date().toISOString()),
        status: (payload?.status ?? 'CREATED') as PublicGame['status'],
        ticket_price: Number(payload?.ticket_price ?? 0),
        booking_status: (payload?.booking_status ?? 'OPEN') as PublicGame['booking_status'],
        website_status: (payload?.website_status ?? 'OPEN') as PublicGame['website_status'],
        agent: payload?.agent ?? null,
        active_theme: payload?.active_theme ?? incoming.active_theme,
        is_active: true,
      }

      if (nextGame.active_theme) {
        setAdminTheme(nextGame.active_theme)
      }
      setActiveTheme(nextGame.active_theme ?? null)
      setGames([nextGame])
      setSelectedGameId(nextGameId)
      setSummary(null)
      setPrizes([])
      setTickets([])
      setHistoryWinners([])
      setTicketsFromBackend(nextGameId, [])
      clearWinnerQueue()
    })

    const unsubGameRecreated = socketManager.subscribe('game_recreated', (event: unknown) => {
      const payload = (event as { data?: GameRecreatedSocketPayload }).data
      const nextGameId = typeof payload?.new_game_id === 'string' ? payload.new_game_id : ''
      if (!nextGameId) return
      setGameUpdatedBanner('Game has been updated.')
      void hydrateCurrentGame()
    })

    const unsubTicketsGenerated = socketManager.subscribe('tickets_generated', async (event: unknown) => {
      const payload = (event as { data?: { game_id?: string } }).data
      const eventGameId = typeof payload?.game_id === 'string' ? payload.game_id : ''
      if (!eventGameId || !currentGameIdRef.current || eventGameId !== currentGameIdRef.current) return
      await refreshTicketsForGame(eventGameId)
    })

    const unsubTicketBooked = socketManager.subscribe('ticket_booked', async (event: unknown) => {
      const payload = (
        event as {
          data?: {
            game_id?: string
            ticket_id?: string
            status?: string
          }
        }
      ).data

      const eventGameId = typeof payload?.game_id === 'string' ? payload.game_id : ''
      if (!eventGameId || !currentGameIdRef.current || eventGameId !== currentGameIdRef.current) return

      const ticketId = typeof payload?.ticket_id === 'string' ? payload.ticket_id : ''
      if (ticketId) {
        setTickets((prev) =>
          prev.map((ticket) =>
            ticket.id === ticketId
              ? {
                  ...ticket,
                  status:
                    typeof payload?.status === 'string'
                      ? (payload.status as PlayerTicket['status'])
                      : ticket.status,
                }
              : ticket,
          ),
        )
      }

      await refreshTicketsForGame(eventGameId)
    })

    const unsubLeaderboardUpdate = socketManager.subscribe('LEADERBOARD_UPDATE', (event: unknown) => {
      const payload = event as { data?: unknown }
      const rows = Array.isArray(payload.data) ? payload.data : []
      const nextEntries: LeaderboardEntry[] = rows
        .map((row) => {
          const item = row as Record<string, unknown>
          return {
            user_id: String(item.user_id ?? ''),
            username: String(item.username ?? 'Player'),
            total_marked: Number(item.total_marked ?? 0),
            remaining_for_full_house: Number(item.remaining_for_full_house ?? 0),
            remaining_for_half_seat: Number(item.remaining_for_half_seat ?? 0),
          }
        })
        .filter((entry) => entry.user_id || entry.username)

      setLeaderboard((previous) => (areLeaderboardEntriesEqual(previous, nextEntries) ? previous : nextEntries))
    })

    return () => {
      unsubNewGame()
      unsubGameRecreated()
      unsubTicketsGenerated()
      unsubTicketBooked()
      unsubLeaderboardUpdate()
    }
  }, [
    clearWinnerQueue,
    hydrateCurrentGame,
    refreshTicketsForGame,
    setActiveTheme,
    setTicketsFromBackend,
  ])

  useEffect(() => {
    const activeWinner = winnerQueue[0]
    if (!activeWinner || winnerQueueProcessingRef.current) return

    const winnerName = String(activeWinner.winner_name ?? '').trim()
    const prizeType = String(activeWinner.prize_name ?? '').trim()
    if (!winnerName || !prizeType) {
      dismissWinnerAnnouncement()
      return
    }

    const winnerKey = activeWinner.id || `${winnerName.toLowerCase()}::${prizeType.toUpperCase()}`
    if (announcedWinnerKeysRef.current.has(winnerKey)) {
      dismissWinnerAnnouncement()
      return
    }
    announcedWinnerKeysRef.current.add(winnerKey)

    winnerQueueProcessingRef.current = true
    void (async () => {
      try {
        await handleWinnerAnnouncement(winnerName, prizeType)
      } finally {
        dismissWinnerAnnouncement()
        winnerQueueProcessingRef.current = false
      }
    })()
  }, [dismissWinnerAnnouncement, handleWinnerAnnouncement, winnerQueue])

  useEffect(() => {
    if (!selectedGameId || storeGameId !== selectedGameId) return
    setTickets(liveTickets as PlayerTicket[])
  }, [liveTickets, selectedGameId, storeGameId])

  useEffect(() => {
    if (!selectedGameId || storeGameId !== selectedGameId) return
    if (liveStatus !== 'FINISHED' && calledNumbers.length < 90) return

    setSummary((previous) => {
      if (!previous || previous.game.status === 'FINISHED') return previous
      return {
        ...previous,
        game: {
          ...previous.game,
          status: 'FINISHED',
        },
      }
    })

    setGames((previous) => {
      let changed = false
      const next = previous.map((game) => {
        if (game.id !== selectedGameId || game.status === 'FINISHED') return game
        changed = true
        return {
          ...game,
          status: 'FINISHED' as PublicGame['status'],
        }
      })
      return changed ? next : previous
    })
  }, [calledNumbers.length, liveStatus, selectedGameId, storeGameId])

  const selectedGame = useMemo(
    () => games.find((game) => game.id === selectedGameId) ?? null,
    [games, selectedGameId],
  )

  const mergedWinners = useMemo(() => {
    const wsWinners: PublicWinner[] = liveWinners.map((winner) => ({
      id: winner.id,
      prize_type: winner.prize_type,
      prize_amount: winner.prize_amount ?? 0,
      ticket_number: winner.ticket_number,
      player_name: winner.player_name ?? null,
      won_at: winner.won_at ?? new Date().toISOString(),
    }))
    return dedupeWinners([...historyWinners, ...wsWinners])
  }, [historyWinners, liveWinners])

  const orderedPrizes = useMemo(
    () =>
      [...prizes].sort((a, b) => {
        const aType = normalizePrizeType(a.prize_type)
        const bType = normalizePrizeType(b.prize_type)
        const aLabel = PRIZE_LABEL_MAP[aType] ?? a.prize_type
        const bLabel = PRIZE_LABEL_MAP[bType] ?? b.prize_type
        return aLabel.localeCompare(bLabel)
      }),
    [prizes],
  )

  const effectiveStatus = useMemo(() => {
    if (liveStatus === 'FINISHED') return 'FINISHED'
    if (summary?.game.status === 'FINISHED') return 'FINISHED'
    if (liveStatus === 'RUNNING') return 'RUNNING'
    if (summary?.game.status) return summary.game.status
    return 'CREATED'
  }, [liveStatus, summary?.game.status])
  const isBookingClosed = useMemo(() => {
    const gameStatus = summary?.game.status ?? selectedGame?.status ?? null
    const bookingStatus = summary?.game.booking_status ?? selectedGame?.booking_status ?? null
    return (
      effectiveStatus === 'FINISHED' ||
      effectiveStatus === 'ENDED' ||
      gameStatus === 'FINISHED' ||
      gameStatus === 'ENDED' ||
      bookingStatus === 'CLOSED'
    )
  }, [
    effectiveStatus,
    selectedGame?.booking_status,
    selectedGame?.status,
    summary?.game.booking_status,
    summary?.game.status,
  ])

  const displayCalledNumbers = isNumberUiFrozen ? frozenDisplayRef.current.calledNumbers : calledNumbers
  const displayCurrentNumber = isNumberUiFrozen ? frozenDisplayRef.current.currentNumber : currentNumber
  const calledSet = useMemo(() => new Set(displayCalledNumbers), [displayCalledNumbers])

  const lockedPrizeSet = useMemo(() => {
    const set = new Set<string>(lockedPrizeTypes)
    prizes.forEach((prize) => {
      if (prize.claimed) set.add(prize.prize_type)
    })
    return set
  }, [lockedPrizeTypes, prizes])

  const goToFinished = () => {
    if (!selectedGameId) return
    navigate(`/finished?gameId=${selectedGameId}`)
  }

  return (
    <main className="live-shell">
      <AnnouncementBanner gameId={selectedGameId || undefined} enableSound={soundEnabled} />
      <WinnerPopup
        visible={winnerPopup.visible}
        winnerName={winnerPopup.winnerName}
        prizeType={winnerPopup.prizeType}
        enableSound={soundEnabled}
      />
      {gameUpdatedBanner && <section className="live-message">{gameUpdatedBanner}</section>}
      <section className="live-header-card">
        <div className="live-header-top">
          <h1>{selectedGame?.name || summary?.game.name || 'Live Tambola'}</h1>
          <div className="live-header-actions">
            <button type="button" className="ghost-btn" onClick={handleToggleSound}>
              Sound: {soundEnabled ? 'ON' : 'OFF'}
            </button>
            {soundEnabled && !audioUnlocked && (
              <button type="button" className="primary-btn" onClick={() => void unlockAudio()}>
                Enable Sound
              </button>
            )}
            <button type="button" className="ghost-btn" onClick={() => navigate('/')}>
              Lobby
            </button>
            <button
              type="button"
              className="ghost-btn"
              onClick={handleThemeToggle}
              disabled={isThemeLocked}
            >
              Theme: {formatThemeLabel(theme)}
            </button>
            {effectiveStatus === 'FINISHED' && (
              <button type="button" className="primary-btn" onClick={goToFinished}>
                View Summary
              </button>
            )}
          </div>
        </div>

        <div className="live-game-picker">
          <label htmlFor="live-game-picker">Game</label>
          <select
            id="live-game-picker"
            value={selectedGameId}
            onChange={(event) => setSelectedGameId(event.target.value)}
            disabled={!games.length}
          >
            {!games.length && <option value="">No game</option>}
            {games.map((game) => (
              <option key={game.id} value={game.id}>
                {game.name} - {formatDateTimeInIST(game.date)} ({game.status})
              </option>
            ))}
          </select>
        </div>

        <div className="live-meta-grid">
          <div>
            <span>Status</span>
            <strong>{effectiveStatus}</strong>
          </div>
          <div>
            <span>Current Number</span>
            <strong>{displayCurrentNumber ?? '--'}</strong>
          </div>
          <div>
            <span>Called</span>
            <strong>{displayCalledNumbers.length}/90</strong>
          </div>
          <div>
            <span>Booking</span>
            <strong>{summary?.game.booking_status ?? selectedGame?.booking_status ?? '--'}</strong>
          </div>
        </div>
        {(audioBlockedMessage || bingoAnnouncement) && (
          <div className="live-bingo-call">{audioBlockedMessage || bingoAnnouncement}</div>
        )}
      </section>

      {loading && <section className="live-message">Loading live game...</section>}
      {error && <section className="live-message error">{error}</section>}

      {!loading && !error && (
        <>
          <Leaderboard entries={leaderboard} />

          <section className="live-card">
            <h2>Number Board</h2>
            <div className={`live-number-board ${isNumberUiFrozen ? 'frozen' : ''}`}>
              {Array.from({ length: 90 }, (_, index) => {
                const number = index + 1
                return (
                  <div
                    key={number}
                    className={`live-number-cell ${calledSet.has(number) ? 'called' : ''}`}
                  >
                    {number}
                  </div>
                )
              })}
            </div>
            <div className="live-last-called">
              <div className="live-last-called__head">
                <span>Last Called Numbers</span>
                <strong>{displayCalledNumbers.length}</strong>
              </div>
              {displayCalledNumbers.length > 0 ? (
                <div className="live-last-called__grid">
                  {displayCalledNumbers.map((number, index) => {
                    const isLatest = index === displayCalledNumbers.length - 1
                    return (
                      <div
                        key={`${number}-${index}`}
                        className={`live-last-called__chip ${isLatest ? 'latest' : ''}`}
                      >
                        {number}
                      </div>
                    )
                  })}
                </div>
              ) : (
                <p className="live-last-called__empty">No numbers called yet.</p>
              )}
            </div>
          </section>

          <section className="live-card">
            <h2>Prize Monitor</h2>
            <div className="live-prize-grid">
              {orderedPrizes.map((prize) => {
                const normalizedPrizeType = normalizePrizeType(prize.prize_type)
                const winner = mergedWinners.find(
                  (item) => normalizePrizeType(item.prize_type) === normalizedPrizeType,
                )
                const claimed = lockedPrizeSet.has(prize.prize_type) || lockedPrizeSet.has(normalizedPrizeType)
                return (
                  <article key={`${prize.prize_type}-${prize.amount}`} className={`prize-tile ${claimed ? 'claimed' : ''}`}>
                    <header>{PRIZE_LABEL_MAP[normalizedPrizeType] ?? prize.prize_type}</header>
                    <p>Amount: {prize.amount}</p>
                    <p>Status: {claimed ? 'CLAIMED' : 'OPEN'}</p>
                    <p>Winner: {winner ? `${winner.player_name ?? 'Player'} (#${winner.ticket_number})` : '--'}</p>
                  </article>
                )
              })}
            </div>
          </section>

          <section className="live-card">
            <h2>Winners</h2>
            <div className="live-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Prize</th>
                    <th>Player</th>
                    <th>Ticket</th>
                  </tr>
                </thead>
                <tbody>
                  {mergedWinners.length === 0 && (
                    <tr>
                      <td colSpan={3}>No winners yet.</td>
                    </tr>
                  )}
                  {mergedWinners.map((winner) => (
                    <tr key={winner.id ? String(winner.id) : `${winner.prize_type}:${winner.ticket_number}:${winner.player_name ?? ''}`}>
                      <td>{PRIZE_LABEL_MAP[winner.prize_type] ?? winner.prize_type}</td>
                      <td>{winner.player_name ?? 'Player'}</td>
                      <td>{winner.ticket_number}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="live-card">
            <h2>Tickets</h2>
            <LiveTicketGrid tickets={tickets} bookingClosed={isBookingClosed} />
          </section>
        </>
      )}

    </main>
  )
}

export default LiveGame
