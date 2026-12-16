// Shinjuku private AI: the plugin's page in the Hermes app. The steps and the questions come from setup_page.py and from the
// wallet itself; this file only draws them and sends the person's click.
import {
  Button, Checkbox, CopyButton, host, Input, Loader, ROUTES_AREA, Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
  SIDEBAR_NAV_AREA, useQuery, useValue
} from '@hermes/plugin-sdk'
import { useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'shinjuku-ai'
const PATH = '/shinjuku-ai'
const MARKET = '/capabilities'
const STAY = 5
const YES_BOXES = ['confirm', 'direct'] // "direct": the setup files straight from Shinjuku's site, on a network that blocks Tor
const quiet = 'text-sm text-muted-foreground whitespace-pre-line'
const box = 'flex flex-col gap-4 rounded-lg border border-border p-4'
const row = (...children) => jsxs('div', { className: 'flex flex-wrap items-center gap-2', children })

function Field({ name, field, value, set }) {
  const id = `${ID}-${name}`
  const label = jsx('label', { htmlFor: id, className: 'text-sm font-medium', children: field.title || name })
  const why = field.description && jsx('p', { className: quiet, children: field.description })
  if (field.type === 'boolean') {
    return jsxs('div', {
      className: 'flex items-start gap-3',
      children: [
        jsx(Checkbox, { id, checked: value === true, onCheckedChange: on => set(on === true) }),
        jsxs('div', { className: 'flex flex-col gap-1', children: [label, why] })
      ]
    })
  }
  return jsxs('div', {
    className: 'flex flex-col gap-1',
    children: [
      label,
      why,
      field.enum
        ? jsxs(Select, {
            value: value || undefined,
            onValueChange: set,
            children: [
              jsx(SelectTrigger, { id, className: 'w-full', children: jsx(SelectValue, { placeholder: 'Choose one' }) }),
              jsx(SelectContent, {
                children: field.enum.map((item, at) => jsx(SelectItem, { value: item, children: field.enumNames?.[at] || item }, item))
              })
            ]
          })
        : jsx(Input, { id, value: value || '', maxLength: field.maxLength, onChange: event => set(event.target.value) })
    ]
  })
}

function Question({ form, send }) {
  const fields = Object.entries(form.schema.properties || {})
  const [values, setValues] = useState(() => Object.fromEntries(fields.map(([name, field]) => [name, field.default])))
  const [first, ...rest] = form.message.split('\n')
  // A wallet question has its own yes box (YES_BOXES): the button is that yes. Its setup also offers a private AI tool for
  // the app that asks ("privateInference", off by default): this page sets up the private AI itself, so it stays off.
  const shown = fields.filter(([name]) => !YES_BOXES.includes(name) && name !== 'privateInference')
  const missing = (form.schema.required || []).some(name => name !== 'confirm' && (values[name] === undefined || values[name] === ''))
  const accept = () => {
    const content = Object.fromEntries(Object.entries(values).filter(([, value]) => value !== undefined && value !== ''))
    for (const name of YES_BOXES) if (name in values) content[name] = true
    send('/answer', { form: form.id, accept: true, content })
  }
  return jsxs('div', {
    className: box,
    children: [
      jsx('p', { className: 'font-medium', children: first }),
      rest.length > 0 && jsx('p', { className: quiet, children: rest.join('\n') }),
      ...shown.map(([name, field]) =>
        jsx(Field, { name, field, value: values[name], set: value => setValues(old => ({ ...old, [name]: value })) }, name)),
      row(
        jsx(Button, { disabled: missing, onClick: accept, children: form.yes }, 'yes'),
        jsx(Button, { variant: 'outline', onClick: () => send('/answer', { form: form.id, accept: false }), children: form.no }, 'no')
      )
    ]
  })
}

function Money({ money }) {
  return jsxs('div', {
    className: box,
    children: [
      money.picture && jsx('img', { src: money.picture, alt: 'QR code of the address', className: 'h-44 w-44 rounded bg-white p-1' }),
      row(
        jsx('code', { className: 'break-all text-sm select-all', children: money.address }, 'address'),
        jsx(CopyButton, { text: money.address, label: 'Copy the address' }, 'copy')
      )
    ]
  })
}

function Welcome({ data, send }) {
  const button = (words, only, variant) => jsx(Button, { variant, onClick: () => send('/start', { only }), children: words }, words)
  if (data.allowed && data.private) {
    const chat = () => {
      void send('/home', {})
      host.navigate('/')
    }
    return jsxs('div', {
      className: box,
      children: [
        jsx('p', { className: 'font-medium', children: 'Shinjuku private AI is ready in Hermes.' }),
        jsx('p', { className: quiet, children: `A new chat uses the private model ${data.model}.${data.say ? '\n' + data.say : ''}` }),
        row(
          jsx(Button, { onClick: chat, children: 'Start a chat' }, 'chat'),
          button('Add money', 'money', 'outline'),
          button('Choose another model', 'model', 'outline')
        )
      ]
    })
  }
  if (data.allowed) {
    return jsxs('div', {
      className: box,
      children: [
        jsx('p', { className: 'font-medium', children: 'Hermes does not use Shinjuku private AI now.' }),
        jsx('p', {
          className: quiet,
          children: `${data.model ? `Hermes uses the model ${data.model}` : 'Hermes uses no Shinjuku model'}. Chats with it do not go through your Shinjuku wallet.`
        }),
        row(button('Use a private model', 'model'))
      ]
    })
  }
  if (data.held && data.installed) {
    return jsxs('div', {
      className: box,
      children: [
        jsx('p', {
          className: 'font-medium',
          children: data.refused ? 'Hermes may not use your Shinjuku wallet now.' : "Your wallet's private AI gives no answer now."
        }),
        jsx('p', {
          className: quiet,
          children: (data.refused
            ? 'A question to a private model gets no answer, and your wallet pays nothing. To use it again, press the button. This page then asks you first.'
            : 'It can still be starting: wait a minute. If this stays, press the button to start it again. This page then asks you first.') +
            (data.say ? `\n${data.say}` : '')
        }),
        row(button(data.refused ? 'Allow Hermes again' : 'Start it again', 'again'))
      ]
    })
  }
  const can = !data.mac && (data.installed || data.installable)
  return jsxs('div', {
    className: box,
    children: [
      jsx('p', { className: 'font-medium', children: 'Private AI models in Hermes, paid from your own wallet. No account and no card.' }),
      !data.mac && jsx('p', {
        className: quiet,
        children: 'You pay in USDC, a digital dollar: 1 USDC is worth about 1 US dollar. Our first questions to DeepSeek in a new chat cost less than ' +
          '0.01 USDC each in December 2026. You add money at the last step.'
      }),
      jsx('p', {
        className: quiet,
        children: data.mac
          ? 'The Shinjuku wallet does not run on macOS yet.'
          : data.installed
            ? 'Your Shinjuku wallet is on this computer. This button starts it. It asks you before Hermes may use it.'
            : data.installable
              ? 'This button installs and starts the Shinjuku wallet on this computer. The wallet holds your money and pays for each ' +
                'answer. It is a separate program by Shinjuku, and its code is not public. Hermes downloads its installer from ' +
                'shinjukustaition.com, which sees your IP address then, and checks the file before it runs. The wallet then asks ' +
                'you its own questions on this page.'
              : `This needs the Shinjuku wallet. Install it from ${data.page}, then come back here.`
      }),
      can && row(button('Set up for me', ''))
    ]
  })
}

function Page({ ctx, scope }) {
  const query = useQuery({
    queryKey: [ID, 'state', scope],
    queryFn: () => ctx.rest('/state'),
    retry: false,
    refetchInterval: 1000
  })
  const data = query.data
  const [busy, setBusy] = useState(false)
  const send = async (path, body) => {
    if (busy) return
    setBusy(true)
    try {
      await ctx.rest(path, { method: 'POST', body })
    } catch {
      host.notify({ kind: 'error', message: 'Hermes did not take this click. Try again.' })
    }
    await query.refetch()
    setBusy(false)
  }
  const running = data?.state === 'running'
  const again = running || !data ? null : data.state
  const page = jsxs('div', {
    className: 'mx-auto flex w-full max-w-2xl flex-col gap-4 p-6',
    children: [
      jsx('h2', { className: 'text-lg font-medium', children: 'Shinjuku private AI' }),
      !data && jsx('p', { className: quiet, children: query.error ? 'This page cannot reach the plugin in Hermes yet. Wait a minute.' : 'Loading…' }),
      (running || again === 'stopped') && jsx('ol', {
        className: 'flex flex-col gap-1 text-sm',
        children: data.steps.map((step, at) => {
          const past = at < data.step
          const here = at === data.step
          return jsx('li', {
            className: here ? 'font-medium' : 'text-muted-foreground',
            children: `${past ? '✓' : at + 1 + '.'} ${step}`
          }, step)
        })
      }),
      running && data.say && !data.form && row(!data.money && jsx(Loader, { className: 'size-4' }, 'wait'), jsx('p', { className: 'text-sm', children: data.say }, 'say')),
      running && data.form && jsx(Question, { form: data.form, send }, data.form.id),
      running && data.money && !data.form && jsx(Money, { money: data.money }),
      running && data.detail && jsx('p', { className: quiet, children: data.detail }),
      running && !data.form && data.step === data.steps.length - 1 && row(
        jsx(Button, { variant: 'outline', onClick: () => send('/later', {}), children: 'I will add money later' }, 'later')
      ),
      (again === 'idle' || again === 'done') && jsx(Welcome, { data, send }),
      again === 'stopped' && jsxs('div', {
        className: box,
        children: [
          jsx('p', { className: 'text-sm', children: data.say }),
          row(jsx(Button, { onClick: () => send('/home', {}), children: 'Back' }, 'back'))
        ]
      })
    ]
  })
  return jsx('div', { className: 'h-full w-full overflow-y-auto', children: page })
}

function Scoped({ ctx }) {
  const scope = JSON.stringify([useValue(host.state.connectionId), useValue(host.state.profile)])
  return jsx(Page, { ctx, scope }, scope)
}

// Once, right after the install, the page opens by itself, so the user sees what to do next. The app can load this
// file again during an install, and its install dialog goes to the plugin list when it ends. So the page counts as
// opened only after it stayed on the screen for a few seconds, or after the user went to another page.
function openAfterInstall(ctx) {
  const start = Date.now()
  let opened = false
  let stayed = 0
  const stop = ctx.setInterval(() => {
    const here = window.location.hash.replace(/^#/, '')
    if (here.startsWith(PATH)) {
      stayed += 1
    } else if (!opened || here.startsWith(MARKET)) {
      stayed = 0
      opened = true
      host.navigate(PATH)
    } else {
      stayed = STAY
    }
    if (stayed >= STAY || Date.now() - start > 60_000) {
      ctx.storage.set('opened', true)
      stop()
    }
  }, 1000)
}

export default {
  id: ID,
  name: 'Shinjuku private AI',
  register(ctx) {
    ctx.register({ id: 'page', area: ROUTES_AREA, data: { path: PATH }, render: () => jsx(Scoped, { ctx }) })
    ctx.register({ id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Shinjuku private AI', codicon: 'lock' } })
    if (!ctx.storage.get('opened', false)) {
      openAfterInstall(ctx)
    }
  }
}
