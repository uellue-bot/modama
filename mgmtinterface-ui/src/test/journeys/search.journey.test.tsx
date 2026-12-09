import {act, screen, within} from '@testing-library/react'
import {beforeEach, describe, expect, it} from 'vitest'
import {installApiMock, type ApiHandler} from '../api-mock'
import {renderApp, signIn} from '../render'
import {baseWorld} from '../world'

const DECK = '/adhoc/rdm-challenge/ada-example/modama-gui/midterm-review-v0.1.pptx'

const ANSWER = {
    answer:
        'Ada Example has three decks, newest first:\n\n' +
        `1. \`${DECK}\`, 2026-06-29\n` +
        '2. `/adhoc/rdm-challenge/ada-example/modama-gui/kickoff-v0.2.pptx`, 2026-02-24\n',
    model: 'alias-large',
    seconds: 12.3,
    tools: [{tool: 'search', arguments: {person: 'Ada Example', order: 'newest'}}],
}

const SEARCHED = {
    type: 'search',
    ...ANSWER.tools[0],
    result: {
        total: 3,
        hits: [{path: DECK, type: 'application/vnd.ms-powerpoint', modified: '2026-06-29T10:00:00Z', description: 'Midterm review'}],
    },
}

/** The events of AI mode as the search API streams them, one JSON object per line. */
function lines(...events: object[]): string {
    return events.map((e) => JSON.stringify(e) + '\n').join('')
}

/** A stream of the search API that the test feeds event by event, as the model works. */
function feed() {
    let controller!: ReadableStreamDefaultController<Uint8Array>
    const stream = new ReadableStream<Uint8Array>({start: (c) => void (controller = c)})
    return {
        stream,
        send: (...events: object[]) => controller.enqueue(new TextEncoder().encode(lines(...events))),
        close: () => controller.close(),
    }
}

/** What the search API streams for a question: a search, the answer in two pieces, the end. */
const STREAM = lines(
    {type: 'model', model: 'alias-large'},
    {type: 'text', text: 'Let me look.'}, // thought aloud before a search: dropped
    SEARCHED,
    {type: 'text', text: ANSWER.answer.slice(0, 20)},
    {type: 'text', text: ANSWER.answer.slice(20)},
    {type: 'done', ...ANSWER},
)

function searchWorld(ask: ApiHandler['respond']): ApiHandler[] {
    return [
        {
            method: 'GET',
            path: '/search-api/examples',
            respond: () => ({body: {examples: ['Who created NumPy files in 2025?', 'Find Merlin acquisitions']}}),
        },
        {method: 'POST', path: '/search-api/ask/stream', respond: ask},
        ...baseWorld(),
    ]
}

/**
 * Journey — the search: a question in plain words, the answer with the datasets
 * it found linked into the data browser, example questions as buttons.
 */
describe('journey: the search', () => {
    beforeEach(() => signIn('user1'))

    it('is linked from the header', async () => {
        installApiMock(searchWorld(() => ({raw: STREAM})))
        const {user} = renderApp({route: '/projects'})
        await user.click(await screen.findByRole('link', {name: 'Search'}))
        expect(await screen.findByRole('heading', {name: 'Search'})).toBeInTheDocument()
    })

    it('answers a question, with the datasets linked to their folders', async () => {
        const api = installApiMock(searchWorld(() => ({raw: STREAM})))
        const {user, router} = renderApp({route: '/search'})

        await user.type(await screen.findByRole('searchbox', {name: 'Question'}), "Ada's latest decks")
        await user.click(screen.getByRole('button', {name: 'Search'}))

        expect(await screen.findByText(/three decks, newest first/)).toBeInTheDocument()
        expect(new URLSearchParams(router.state.location.search).get('q')).toBe("Ada's latest decks")
        expect(api.matching('POST', '/search-api/ask/stream')[0].params.get('question')).toBe("Ada's latest decks")
        const link = screen.getByRole('link', {name: /midterm-review-v0\.1\.pptx/})
        expect(link).toHaveAttribute('href', '/browse?path=/adhoc/rdm-challenge/ada-example/modama-gui')
        const how = screen.getByText(/How it searched \(1 search, 12.3 s, alias-large\)/)
        expect(within(how.closest('details')!).getByText(/"person":"Ada Example"/)).toBeInTheDocument()
    })

    it('offers the example questions and asks one when clicked', async () => {
        const api = installApiMock(searchWorld(() => ({raw: STREAM})))
        const {user} = renderApp({route: '/search'})

        await user.click(await screen.findByRole('button', {name: 'Find Merlin acquisitions'}))

        await screen.findByText(/three decks/)
        expect(api.matching('POST', '/search-api/ask/stream')[0].params.get('question')).toBe('Find Merlin acquisitions')
        expect(screen.queryByRole('button', {name: 'Find Merlin acquisitions'})).not.toBeInTheDocument()
    })

    it('asks the question in the address when opened from a link', async () => {
        const api = installApiMock(searchWorld(() => ({raw: STREAM})))
        renderApp({route: '/search?q=Find%20Merlin%20acquisitions'})

        await screen.findByText(/three decks/)
        expect(api.matching('POST', '/search-api/ask/stream')).toHaveLength(1)
        expect(screen.getByRole('searchbox', {name: 'Question'})).toHaveValue('Find Merlin acquisitions')
    })

    it('says so when the search fails', async () => {
        installApiMock(searchWorld(() => ({status: 502, body: {detail: 'the language model did not answer'}})))
        renderApp({route: '/search?q=anything'})

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'The search failed: the language model did not answer.',
        )
    })

    it('shows the first hits and the answer as it comes, before it is complete', async () => {
        const {stream, send, close} = feed()
        installApiMock(searchWorld(() => ({raw: stream})))
        renderApp({route: '/search?q=Ada%27s%20latest%20decks'})

        send({type: 'model', model: 'alias-large'}, SEARCHED)
        const first = await screen.findByRole('region', {name: 'First hits'})
        expect(within(first).getByRole('link', {name: DECK})).toHaveAttribute(
            'href', '/browse?path=/adhoc/rdm-challenge/ada-example/modama-gui',
        )
        expect(first).toHaveTextContent('2026-06-29 · Midterm review')
        expect(screen.getByRole('status')).toHaveTextContent('Searching…')

        send({type: 'text', text: 'Ada Example has three decks'})
        expect(await screen.findByText('Ada Example has three decks')).toBeInTheDocument()
        expect(screen.getByRole('status')).toHaveTextContent('Writing the answer…')

        send({type: 'text', text: ANSWER.answer.slice(27)}, {type: 'done', ...ANSWER})
        close()
        expect(await screen.findByText(/How it searched/)).toBeInTheDocument()
        expect(screen.queryByRole('status')).not.toBeInTheDocument()
        expect(screen.queryByRole('region', {name: 'First hits'})).not.toBeInTheDocument()
    })

    it('drops what came before, when the next model starts or the model searches', async () => {
        const {stream, send} = feed()
        installApiMock(searchWorld(() => ({raw: stream})))
        renderApp({route: '/search?q=anything'})

        send({type: 'model', model: 'alias-large'}, {type: 'text', text: 'Half an ans'})
        expect(await screen.findByText('Half an ans')).toBeInTheDocument()
        send({type: 'model', model: 'alias-fast'}, {type: 'text', text: 'Let me look.'})
        expect(await screen.findByText('Let me look.')).toBeInTheDocument()
        expect(screen.queryByText('Half an ans')).not.toBeInTheDocument()
        send(SEARCHED)
        await screen.findByRole('region', {name: 'First hits'})
        expect(screen.queryByText('Let me look.')).not.toBeInTheDocument()
    })

    it('shows only the new question, when the address changes while the last is answered', async () => {
        // The button waits for the answer, but the address can change: back, forward, a link
        const first = feed()
        const second = feed()
        const streams = [first.stream, second.stream]
        installApiMock(searchWorld(() => ({raw: streams.shift()!})))
        const {router} = renderApp({route: '/search?q=first'})
        first.send({type: 'model', model: 'alias-large'}, {type: 'text', text: 'About the first'})
        await screen.findByText('About the first')

        await act(() => router.navigate('/search?q=second'))
        second.send({type: 'model', model: 'alias-large'}, SEARCHED)
        // The old request ends after the new one started (the stub ignores the abort, so
        // the end comes from here): its end must not touch the page
        first.send({type: 'text', text: 'Late text of the first'})
        first.close()

        expect(await screen.findByRole('region', {name: 'First hits'})).toBeInTheDocument()
        expect(screen.getByRole('status')).toHaveTextContent('Searching…')
        expect(screen.queryByText('About the first')).not.toBeInTheDocument()
    })

    it('says so when the language model fails while answering', async () => {
        installApiMock(searchWorld(() => ({
            raw: lines({type: 'model', model: 'alias-large'},
                {type: 'error', detail: 'the language model did not answer: alias-large: HTTP 503'}),
        })))
        renderApp({route: '/search?q=anything'})
        expect(await screen.findByRole('alert')).toHaveTextContent(
            'The search failed: the language model did not answer: alias-large: HTTP 503.',
        )
    })

    it('says so when the answer breaks off', async () => {
        installApiMock(searchWorld(() => ({raw: lines({type: 'model', model: 'alias-large'}, SEARCHED)})))
        renderApp({route: '/search?q=anything'})
        expect(await screen.findByRole('alert')).toHaveTextContent('The search stopped before it answered.')
    })

    it('shows no examples when the search has none', async () => {
        installApiMock([
            {method: 'GET', path: '/search-api/examples', respond: () => ({body: {examples: []}})},
            ...baseWorld(),
        ])
        renderApp({route: '/search'})
        await screen.findByRole('heading', {name: 'Search'})
        expect(screen.queryByText('Try')).not.toBeInTheDocument()
    })
})
