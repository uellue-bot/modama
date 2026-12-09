import {screen, within} from '@testing-library/react'
import {beforeEach, describe, expect, it} from 'vitest'
import {installApiMock, type ApiHandler} from '../api-mock'
import {renderApp, signIn} from '../render'
import {baseWorld} from '../world'

const ANSWER = {
    answer:
        'Ada Example has three decks, newest first:\n\n' +
        '1. `/adhoc/rdm-challenge/ada-example/modama-gui/midterm-review-v0.1.pptx`, 2026-06-29\n' +
        '2. `/adhoc/rdm-challenge/ada-example/modama-gui/kickoff-v0.2.pptx`, 2026-02-24\n',
    model: 'alias-large',
    seconds: 12.3,
    tools: [{tool: 'search', arguments: {person: 'Ada Example', order: 'newest'}}],
}

function searchWorld(ask: ApiHandler['respond']): ApiHandler[] {
    return [
        {
            method: 'GET',
            path: '/search-api/examples',
            respond: () => ({body: {examples: ['Who created NumPy files in 2025?', 'Find Merlin acquisitions']}}),
        },
        {method: 'POST', path: '/search-api/ask', respond: ask},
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
        installApiMock(searchWorld(() => ({body: ANSWER})))
        const {user} = renderApp({route: '/projects'})
        await user.click(await screen.findByRole('link', {name: 'Search'}))
        expect(await screen.findByRole('heading', {name: 'Search'})).toBeInTheDocument()
    })

    it('answers a question, with the datasets linked to their folders', async () => {
        const api = installApiMock(searchWorld(() => ({body: ANSWER})))
        const {user, router} = renderApp({route: '/search'})

        await user.type(await screen.findByRole('searchbox', {name: 'Question'}), "Ada's latest decks")
        await user.click(screen.getByRole('button', {name: 'Search'}))

        expect(await screen.findByText(/three decks, newest first/)).toBeInTheDocument()
        expect(new URLSearchParams(router.state.location.search).get('q')).toBe("Ada's latest decks")
        expect(api.matching('POST', '/search-api/ask')[0].params.get('question')).toBe("Ada's latest decks")
        const link = screen.getByRole('link', {name: /midterm-review-v0\.1\.pptx/})
        expect(link).toHaveAttribute('href', '/browse?path=/adhoc/rdm-challenge/ada-example/modama-gui')
        const how = screen.getByText(/How it searched \(1 search, 12.3 s, alias-large\)/)
        expect(within(how.closest('details')!).getByText(/"person":"Ada Example"/)).toBeInTheDocument()
    })

    it('offers the example questions and asks one when clicked', async () => {
        const api = installApiMock(searchWorld(() => ({body: ANSWER})))
        const {user} = renderApp({route: '/search'})

        await user.click(await screen.findByRole('button', {name: 'Find Merlin acquisitions'}))

        await screen.findByText(/three decks/)
        expect(api.matching('POST', '/search-api/ask')[0].params.get('question')).toBe('Find Merlin acquisitions')
        expect(screen.queryByRole('button', {name: 'Find Merlin acquisitions'})).not.toBeInTheDocument()
    })

    it('asks the question in the address when opened from a link', async () => {
        const api = installApiMock(searchWorld(() => ({body: ANSWER})))
        renderApp({route: '/search?q=Find%20Merlin%20acquisitions'})

        await screen.findByText(/three decks/)
        expect(api.matching('POST', '/search-api/ask')).toHaveLength(1)
        expect(screen.getByRole('searchbox', {name: 'Question'})).toHaveValue('Find Merlin acquisitions')
    })

    it('says so when the search fails', async () => {
        installApiMock(searchWorld(() => ({status: 502, body: {detail: 'the language model did not answer'}})))
        renderApp({route: '/search?q=anything'})

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'The search failed: the language model did not answer.',
        )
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
