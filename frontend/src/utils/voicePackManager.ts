import type { VoiceMode } from '@/app/store/voiceMode.store'
import { REST_BASE_URL } from '@/config'
import { tenantHeaders } from '@/utils/tenant'

export type VoicePackManifest = {
  pack: string
  label: string
  tenant?: string | number | null
  version: string
  model_id?: string
  clips: Record<string, string>
  missing?: string[]
  total_clips?: number
  available_clips?: number
  ready?: boolean
}

const VOICE_PACK_CACHE_STORAGE = 'housie-voice-packs-v1'
const PRELOAD_CONCURRENCY = 4

const manifests = new Map<string, VoicePackManifest>()
const manifestRequests = new Map<string, Promise<VoicePackManifest | null>>()
const clipObjectUrls = new Map<string, string>()
const clipRequests = new Map<string, Promise<string | null>>()
const preloadRequests = new Map<string, Promise<number>>()

const normalizeBaseUrl = (value: string): string => value.replace(/\/+$/, '')

export const resolveVoicePackKey = (mode: VoiceMode): string =>
  mode === 'FUNNY_CRAZY' ? 'funny_comedic' : String(mode || '').toLowerCase()

const buildApiUrl = (path: string): string => {
  const base = normalizeBaseUrl(REST_BASE_URL || '')
  if (!base) return path
  return `${base}${path.startsWith('/') ? '' : '/'}${path}`
}

const resolveAssetUrl = (raw: string): string => {
  const value = String(raw || '').trim()
  if (!value) return ''
  const base =
    normalizeBaseUrl(REST_BASE_URL || '') ||
    (typeof window !== 'undefined' ? window.location.origin : '')
  try {
    const resolved = new URL(value, base || 'http://localhost')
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
    return value
  }
}

const getCacheStorage = async (): Promise<Cache | null> => {
  if (typeof window === 'undefined' || typeof caches === 'undefined') return null
  try {
    return await caches.open(VOICE_PACK_CACHE_STORAGE)
  } catch {
    return null
  }
}

const fetchClipBlob = async (url: string): Promise<Blob> => {
  const cache = await getCacheStorage()
  if (cache) {
    try {
      const cached = await cache.match(url)
      if (cached) return await cached.blob()
    } catch {
      // ignore cache read failures and continue with the network
    }
  }

  const response = await fetch(url, {
    credentials: 'same-origin',
    cache: 'force-cache',
  })
  if (!response.ok) {
    throw new Error(`Voice clip request failed (${response.status})`)
  }

  if (cache) {
    try {
      await cache.put(url, response.clone())
    } catch {
      // Quota/storage errors must not prevent playback.
    }
  }

  return response.blob()
}

export const loadVoicePackManifest = async (
  mode: VoiceMode,
  options: { force?: boolean } = {},
): Promise<VoicePackManifest | null> => {
  if (typeof window === 'undefined') return null
  const packKey = resolveVoicePackKey(mode)
  if (!options.force && manifests.has(packKey)) {
    return manifests.get(packKey) ?? null
  }
  if (!options.force && manifestRequests.has(packKey)) {
    return manifestRequests.get(packKey) ?? null
  }

  const request = (async () => {
    try {
      const response = await fetch(buildApiUrl(`/api/voice/packs/${encodeURIComponent(packKey)}/`), {
        credentials: 'include',
        cache: 'no-cache',
        headers: tenantHeaders(),
      })
      if (!response.ok) return null
      const payload = (await response.json()) as VoicePackManifest
      if (!payload || typeof payload.clips !== 'object' || payload.clips === null) {
        return null
      }
      const previous = manifests.get(packKey)
      if (previous && previous.version !== payload.version) {
        releaseVoicePackObjectUrls(packKey)
      }
      manifests.set(packKey, payload)
      return payload
    } catch {
      return null
    } finally {
      manifestRequests.delete(packKey)
    }
  })()

  manifestRequests.set(packKey, request)
  return request
}

export const getVoicePackManifestSnapshot = (mode: VoiceMode): VoicePackManifest | null =>
  manifests.get(resolveVoicePackKey(mode)) ?? null

export const hasVoicePackClip = (mode: VoiceMode, clipKey: string): boolean => {
  const manifest = getVoicePackManifestSnapshot(mode)
  return Boolean(manifest?.clips?.[clipKey])
}

const releaseVoicePackObjectUrls = (packKey: string) => {
  Array.from(clipObjectUrls.entries()).forEach(([key, url]) => {
    if (key.split(':')[1] !== packKey) return
    try {
      URL.revokeObjectURL(url)
    } catch {
      // ignore
    }
    clipObjectUrls.delete(key)
  })
}

export const getVoiceClipUrl = async (
  mode: VoiceMode,
  clipKey: string,
): Promise<string | null> => {
  if (typeof window === 'undefined') return null
  const manifest = await loadVoicePackManifest(mode)
  if (!manifest) return null

  const rawUrl = manifest.clips?.[clipKey]
  if (!rawUrl) return null

  const absoluteUrl = resolveAssetUrl(rawUrl)
  if (!absoluteUrl) return null

  const cacheKey = `${manifest.tenant ?? ''}:${manifest.pack}:${manifest.version}:${clipKey}`
  const existing = clipObjectUrls.get(cacheKey)
  if (existing) return existing

  const pending = clipRequests.get(cacheKey)
  if (pending) return pending

  const request = (async () => {
    try {
      const blob = await fetchClipBlob(absoluteUrl)
      const objectUrl = URL.createObjectURL(blob)
      clipObjectUrls.set(cacheKey, objectUrl)
      return objectUrl
    } catch {
      // If Cache API/fetch is unavailable the audio element can still stream
      // the immutable media URL directly.
      return absoluteUrl
    } finally {
      clipRequests.delete(cacheKey)
    }
  })()

  clipRequests.set(cacheKey, request)
  return request
}

/**
 * Download the whole pack in the background. The first number call can start
 * before this finishes; that single clip is fetched on demand and cached.
 */
export const preloadVoicePack = (mode: VoiceMode): Promise<number> => {
  if (typeof window === 'undefined') return Promise.resolve(0)
  const packKey = resolveVoicePackKey(mode)
  const existing = preloadRequests.get(packKey)
  if (existing) return existing

  const request = (async () => {
    const manifest = await loadVoicePackManifest(mode)
    if (!manifest) return 0

    const clipKeys = Object.keys(manifest.clips ?? {})
    if (clipKeys.length === 0) return 0

    let cursor = 0
    let loaded = 0
    const worker = async () => {
      while (cursor < clipKeys.length) {
        const index = cursor
        cursor += 1
        const clipKey = clipKeys[index]
        const url = await getVoiceClipUrl(mode, clipKey).catch(() => null)
        if (url) loaded += 1
      }
    }

    await Promise.all(
      Array.from({ length: Math.min(PRELOAD_CONCURRENCY, clipKeys.length) }, () => worker()),
    )
    return loaded
  })().finally(() => {
    preloadRequests.delete(packKey)
  })

  preloadRequests.set(packKey, request)
  return request
}
