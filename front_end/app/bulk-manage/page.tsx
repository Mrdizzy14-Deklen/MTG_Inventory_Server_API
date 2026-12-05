'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { ChevronLeft, Check, X } from 'lucide-react';
import { addBulk, removeBulk, BulkCardInput } from '@/lib/mtg-client';

const LINE_PATTERN = /^(?:(\d+)x?\s+)?(.+?)(?:\s+\(([A-Za-z0-9]+)\)(?:\s+(\S+))?)?(?:\s+\*[A-Za-z]+\*)?$/;

function formatNotFoundError(message: string, action: 'Import' | 'Removal'): string[] {
  const match = message.match(/(Cards|Printings) not found in database:(.*)$/);
  if (!match) return [message];

  return [
    `${action} aborted. The following ${match[1].toLowerCase()} were not found:`,
    ...match[2].split(',').map((c: string) => c.trim()),
  ];
}

export default function BulkManagePage() {
  const [cardNames, setCardNames] = useState('');
  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error' | null;
    errors?: string[];
  }>({
    type: null,
  });
  const [isLoading, setIsLoading] = useState(false);

  const parseInputToCards = (): BulkCardInput[] => {
    return cardNames.split('\n').filter(line => line.trim() !== '').map(line => {
      const [, quantity, name, setCode, collectorNumber] = line.trim().match(LINE_PATTERN)!;

      return {
        name: name.trim(),
        quantity: quantity ? parseInt(quantity, 10) : 1,
        set_code: setCode?.toLowerCase(),
        collector_number: collectorNumber,
      };
    });
  };

  const handleAddCards = async () => {
    if (!cardNames.trim()) return;

    setIsLoading(true);
    setFeedback({ type: null });

    try {
      const cards = parseInputToCards();
      const result = await addBulk(cards);

      if (result.status === 'success') {
        setFeedback({ type: 'success' });
        setCardNames('');
      } else {
        setFeedback({
          type: 'error',
          errors: result.errors || [result.message || 'An error occurred'],
        });
      }
    } catch (error: any) {
      console.error('Add bulk failed:', error);

      setFeedback({
        type: 'error',
        errors: formatNotFoundError(error.message || 'Failed to connect to server', 'Import'),
      });
    } finally {
      setIsLoading(false);
    }
  };

  const handleRemoveCards = async () => {
    if (!cardNames.trim()) return;

    setIsLoading(true);
    setFeedback({ type: null });

    try {
      const cards = parseInputToCards();
      const result = await removeBulk(cards);

      if (result.status === 'success') {
        setFeedback({ type: 'success' });
        setCardNames('');
      } else {
        setFeedback({
          type: 'error',
          errors: result.errors || [result.message || 'An error occurred during removal'],
        });
      }
    } catch (error: any) {
      console.error('Remove bulk failed:', error);

      setFeedback({
        type: 'error',
        errors: formatNotFoundError(error.message || 'Failed to connect to server', 'Removal'),
      });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-background p-6">
      <div className="max-w-2xl mx-auto">
        {/* Header */}
        <div className="flex items-center gap-4 mb-8">
          <Link href="/">
            <Button
              variant="ghost"
              size="icon"
              className="text-muted-foreground hover:text-foreground"
            >
              <ChevronLeft size={24} />
            </Button>
          </Link>
          <h1 className="text-3xl font-bold text-foreground">Add/Remove Cards</h1>
        </div>

        {/* Main Card */}
        <div className="bg-card border border-border rounded-lg p-8 space-y-6">
          <p className="text-muted-foreground">
            Enter card names (one per line) to add or remove from your collection.
            Optionally add a quantity, set code and collector number to record a specific printing.
          </p>

          {/* Textarea */}
          <Textarea
            placeholder="Enter card names here (one per line)&#10;Example:&#10;Black Lotus&#10;4 Lightning Bolt&#10;2 Sol Ring (C21) 263&#10;Counterspell (MH2)"
            value={cardNames}
            onChange={(e) => setCardNames(e.target.value)}
            disabled={isLoading}
            className="bg-background border-border text-foreground min-h-64 resize-none disabled:opacity-50"
          />

          {/* Feedback */}
          {feedback.type === 'success' && (
            <div className="flex items-center gap-2 p-4 bg-green-500/10 border border-green-500/20 rounded-lg">
              <Check className="text-green-500" size={20} />
              <span className="text-green-500 font-medium">Cards updated successfully!</span>
            </div>
          )}

          {feedback.type === 'error' && (
            <div className="space-y-2">
              <div className="flex items-center gap-2 p-4 bg-red-500/10 border border-red-500/20 rounded-lg">
                <X className="text-red-500" size={20} />
                <span className="text-red-500 font-medium">
                  {feedback.errors && feedback.errors.length > 1
                    ? feedback.errors[0]
                    : 'Operation failed'}
                </span>
              </div>
              {feedback.errors && (feedback.errors.length > 1 || feedback.errors[0] !== 'Operation failed') && (
                <div className="p-4 bg-muted/30 border border-border rounded-lg max-h-48 overflow-y-auto">
                  <ul className="space-y-1">
                    {feedback.errors.map((error, idx) => {
                      if (idx === 0 && feedback.errors!.length > 1) return null; 
                      return (
                        <li key={idx} className="text-sm text-muted-foreground">
                          • {error}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              )}
            </div>
          )}

          {/* Buttons */}
          <div className="flex gap-4">
            <Button
              onClick={handleAddCards}
              disabled={isLoading || !cardNames.trim()}
              className="flex-1 bg-primary text-primary-foreground hover:bg-primary/90"
            >
              {isLoading ? 'Processing...' : 'Add Cards'}
            </Button>
            <Button
              onClick={handleRemoveCards}
              disabled={isLoading || !cardNames.trim()}
              variant="outline"
              className="flex-1 border-border hover:bg-muted text-foreground"
            >
              {isLoading ? 'Processing...' : 'Remove Cards'}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}