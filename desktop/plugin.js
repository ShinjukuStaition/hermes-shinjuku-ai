// Shinjuku private AI: the plugin's page in the Hermes app. PROOF ONLY (2026-12-16): one button, one checked download.
import { Button, host, ListRow, ROUTES_AREA, SIDEBAR_NAV_AREA, useQuery } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'shinjuku-ai'
const PATH = '/shinjuku-ai'
const MARKET = '/capabilities'
const mb = bytes => `${(bytes / 1e6).toFixed(1)} MB`

function Page({ ctx }) {
  const status = useQuery({
    queryKey: [ID, 'status'],
    queryFn: () => ctx.rest('/status'),
    retry: false,
    refetchInterval: query => (query.state.data?.state === 'running' ? 500 : false)
  })
  const job = status.data
  const start = async () => {
    try {
      await ctx.rest('/download', { method: 'POST', body: {} })
    } catch {
      host.notify({ kind: 'error', message: 'Hermes did not start the download. Try again.' })
    }
    void status.refetch()
  }
  const words = status.error
    ? 'This page cannot reach the plugin in Hermes yet.'
    : !job
      ? 'Loading…'
      : {
          idle: 'It holds your USDC and pays for each answer. Nothing is on this computer yet.',
          running: `Downloading: ${mb(job.done)}${job.total ? ` of ${mb(job.total)}` : ''}`,
          checked: `Downloaded and checked: ${mb(job.done)}, version ${job.version}.`,
          failed: job.error
        }[job.state]

  return jsxs('div', {
    className: 'mx-auto w-full max-w-3xl p-4',
    children: [
      jsx('h2', { className: 'mb-2 text-base font-medium', children: 'Set up Shinjuku private AI' }),
      jsx(ListRow, {
        title: 'Shinjuku wallet',
        description: words,
        action: jsx(Button, {
          size: 'sm',
          disabled: !job || job.state === 'running',
          onClick: start,
          children: job?.state === 'running' ? 'Downloading…' : 'Set up for me'
        })
      })
    ]
  })
}

// Once, right after the install, the page opens by itself, so the user sees what to do next. The app's install dialog
// goes to the plugin list when it ends, which can be after this page opened: then the page opens one more time.
function openAfterInstall(ctx) {
  let tries = 0
  let opened = false
  const stop = ctx.setInterval(() => {
    const here = window.location.hash.replace(/^#/, '')
    if (!opened || here.startsWith(MARKET)) {
      host.navigate(PATH)
      if (opened) {
        stop()
      }
      opened = true
    } else if (++tries > 15 || !here.startsWith(PATH)) {
      stop()
    }
  }, 1000)
}

export default {
  id: ID,
  name: 'Shinjuku private AI',
  register(ctx) {
    ctx.register({ id: 'page', area: ROUTES_AREA, data: { path: PATH }, render: () => jsx(Page, { ctx }) })
    ctx.register({ id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Shinjuku private AI', codicon: 'lock' } })
    if (!ctx.storage.get('opened-2', false)) {
      ctx.storage.set('opened-2', true)
      openAfterInstall(ctx)
    }
  }
}
