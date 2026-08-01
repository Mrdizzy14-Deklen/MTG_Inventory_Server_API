'use client';

import {
  useEffect,
  useState
} from 'react';

import Link from 'next/link';

import {
  RankedCard,
  RankingPairState,
  fetchRankingSession,
  submitRankingChoice,
  resetRankings
} from '@/lib/mtg-client';

import { Button } from '@/components/ui/button';

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL
  || 'https://vm.deklenn.dev';

export default function RankingPage() {
  const [pair, setPair] =
    useState<RankedCard[]>([]);

  const [ranking, setRanking] =
    useState<RankedCard[]>([]);

  const [rankingState, setRankingState] =
    useState<RankingPairState | null>(null);

  const [isLoading, setIsLoading] =
    useState(true);

  const [isSubmitting, setIsSubmitting] =
    useState(false);

  const [error, setError] =
    useState('');

  const loadSession = async () => {
    setIsLoading(true);
    setError('');

    try {
      const session =
        await fetchRankingSession();

      setPair(session.cards);
      setRanking(session.ranking);

      setRankingState({
        phase: session.phase,
        complete: session.complete,
        total_cards: session.total_cards,
        seen_cards: session.seen_cards,
        total_comparisons:
          session.total_comparisons,
        cards: session.cards
      });
    } catch (loadError) {
      console.error(
        'Failed to load rankings:',
        loadError
      );

      setError(
        'Failed to load the ranking session.'
      );
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    loadSession();
  }, []);

  const updateLocalRanking = (
    updatedCards: RankedCard[]
  ) => {
    const updates = new Map(
      updatedCards.map(card => [
        card.oracle_id,
        card
      ])
    );

    setRanking(previous => {
      const next = previous.map(card => {
        const update =
          updates.get(card.oracle_id);

        return update
          ? { ...card, ...update }
          : card;
      });

      next.sort((first, second) => {
        if (
          first.rating
          !== second.rating
        ) {
          return (
            second.rating
            - first.rating
          );
        }

        return first.card_name.localeCompare(
          second.card_name
        );
      });

      return next.map(
        (card, index) => ({
          ...card,
          rank: index + 1
        })
      );
    });
  };

  const chooseCard = async (
    winner: RankedCard,
    loser: RankedCard
  ) => {
    if (isSubmitting) return;

    setIsSubmitting(true);
    setError('');

    try {
      const result =
        await submitRankingChoice(
          winner.oracle_id,
          loser.oracle_id
        );

      updateLocalRanking(result.updated);

      setPair(result.next.cards);
      setRankingState(result.next);
    } catch (submitError) {
      console.error(
        'Failed to submit ranking:',
        submitError
      );

      setError(
        'Failed to save your choice.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleReset = async () => {
    const confirmed = window.confirm(
      'Reset all of your card rankings?'
    );

    if (!confirmed) return;

    setIsSubmitting(true);

    try {
      await resetRankings();
      await loadSession();
    } catch (resetError) {
      console.error(
        'Failed to reset rankings:',
        resetError
      );

      setError(
        'Failed to reset your rankings.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isLoading) {
    return (
      <main className="min-h-screen bg-background flex items-center justify-center">
        <p className="text-muted-foreground animate-pulse">
          Loading ranking session...
        </p>
      </main>
    );
  }

  const totalCards =
    rankingState?.total_cards || 0;

  const seenCards =
    rankingState?.seen_cards || 0;

  const initialProgress =
    totalCards > 0
      ? Math.round(
          (seenCards / totalCards) * 100
        )
      : 0;

  return (
    <main className="min-h-screen bg-background text-foreground">
      <header className="border-b border-border bg-card px-6 py-4">
        <div className="max-w-7xl mx-auto flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">
              Card Ranking
            </h1>

            <p className="text-sm text-muted-foreground mt-1">
              Choose the card you prefer.
            </p>
          </div>

          <div className="flex gap-3">
            <Button
              variant="outline"
              onClick={handleReset}
              disabled={isSubmitting}
            >
              Reset Ranking
            </Button>

            <Link href="/">
              <Button variant="outline">
                Back to Search
              </Button>
            </Link>
          </div>
        </div>
      </header>

      <div className="max-w-7xl mx-auto p-6 space-y-8">
        {error && (
          <div className="rounded-md border border-red-500/40 bg-red-500/10 p-4 text-red-300">
            {error}
          </div>
        )}

        <section className="rounded-xl border border-border bg-card p-5">
          <div className="flex flex-wrap gap-6 justify-between">
            <div>
              <p className="text-sm text-muted-foreground">
                Phase
              </p>

              <p className="font-semibold capitalize">
                {rankingState?.phase || 'initial'}
              </p>
            </div>

            <div>
              <p className="text-sm text-muted-foreground">
                Cards seen
              </p>

              <p className="font-semibold">
                {seenCards} / {totalCards}
              </p>
            </div>

            <div>
              <p className="text-sm text-muted-foreground">
                Comparisons
              </p>

              <p className="font-semibold">
                {rankingState?.total_comparisons || 0}
              </p>
            </div>

            <div>
              <p className="text-sm text-muted-foreground">
                Initial progress
              </p>

              <p className="font-semibold">
                {initialProgress}%
              </p>
            </div>
          </div>

          <div className="mt-4 h-2 rounded-full bg-muted overflow-hidden">
            <div
              className="h-full bg-indigo-600 transition-all"
              style={{
                width: `${initialProgress}%`
              }}
            />
          </div>

          {rankingState?.complete && (
            <p className="mt-4 text-sm text-green-400">
              Your ranking has reached the initial
              confidence target. You may continue
              comparing cards to refine it.
            </p>
          )}
        </section>

        {totalCards < 2 ? (
          <section className="rounded-xl border border-border bg-card p-12 text-center">
            <h2 className="text-xl font-semibold">
              Not enough cards
            </h2>

            <p className="text-muted-foreground mt-2">
              You need at least two different cards
              in your inventory.
            </p>
          </section>
        ) : pair.length === 2 ? (
          <section>
            <h2 className="text-xl font-semibold text-center mb-6">
              Which card do you prefer?
            </h2>

            <div className="grid md:grid-cols-2 gap-8 max-w-4xl mx-auto">
              {pair.map((card, index) => {
                const otherCard =
                  pair[index === 0 ? 1 : 0];

                return (
                  <button
                    key={card.oracle_id}
                    type="button"
                    disabled={isSubmitting}
                    onClick={() =>
                      chooseCard(
                        card,
                        otherCard
                      )
                    }
                    className="group rounded-xl border border-border bg-card p-4 transition-all hover:border-indigo-500 hover:-translate-y-1 hover:shadow-xl disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <div className="aspect-[2.5/3.5] rounded-lg overflow-hidden bg-muted">
                      <img
                        src={`${API_BASE_URL}/images/${card.oracle_id}.jpg`}
                        alt={card.card_name}
                        className="w-full h-full object-contain"
                      />
                    </div>

                    <div className="mt-4 text-left">
                      <h3 className="font-bold text-lg">
                        {card.card_name}
                      </h3>

                      <p className="text-sm text-muted-foreground mt-1">
                        {card.type_line}
                      </p>

                      <p className="text-xs text-muted-foreground mt-2">
                        Owned: {card.quantity}
                      </p>
                    </div>
                  </button>
                );
              })}
            </div>

            {isSubmitting && (
              <p className="text-center text-muted-foreground mt-5 animate-pulse">
                Saving choice...
              </p>
            )}
          </section>
        ) : null}

        <section className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="p-5 border-b border-border">
            <h2 className="text-xl font-semibold">
              Current Ranking
            </h2>

            <p className="text-sm text-muted-foreground mt-1">
              Rankings update after every choice.
            </p>
          </div>

          <div className="max-h-[600px] overflow-y-auto divide-y divide-border">
            {ranking.map(card => (
              <div
                key={card.oracle_id}
                className="flex items-center gap-4 px-5 py-3"
              >
                <div className="w-10 text-center text-lg font-bold text-muted-foreground">
                  #{card.rank}
                </div>

                <img
                  src={`${API_BASE_URL}/images/${card.oracle_id}.jpg`}
                  alt={card.card_name}
                  className="w-12 h-16 object-contain rounded"
                />

                <div className="flex-1 min-w-0">
                  <p className="font-semibold truncate">
                    {card.card_name}
                  </p>

                  <p className="text-xs text-muted-foreground">
                    {card.wins} wins ·{' '}
                    {card.losses} losses ·{' '}
                    {card.comparisons} comparisons
                  </p>
                </div>

                <div className="text-right">
                  <p className="font-mono font-semibold">
                    {Math.round(card.rating)}
                  </p>

                  <p className="text-xs text-muted-foreground">
                    rating
                  </p>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </main>
  );
}