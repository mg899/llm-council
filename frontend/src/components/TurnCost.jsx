import { useState } from 'react';
import './TurnCost.css';

const shortName = (model) => model?.split('/')[1] || model;

const formatTokens = (n) => {
  if (!n) return '0';
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
};

const formatCost = (cost) => {
  if (!cost) return '$0.00';
  if (cost < 0.01) return `$${cost.toFixed(4)}`;
  return `$${cost.toFixed(3)}`;
};

/**
 * Collect per-call usage from every stage of one assistant turn.
 */
function collectUsage(message) {
  const rows = [];
  const add = (stage, entry) => {
    if (entry?.usage) {
      rows.push({ stage, model: entry.model, usage: entry.usage });
    }
  };

  (message.stage1 || []).forEach((entry) => add('Stage 1', entry));
  (message.stage2 || []).forEach((entry) => add('Stage 2', entry));
  if (message.stage3) add('Stage 3', message.stage3);

  if (rows.length === 0) return null;

  const totals = rows.reduce(
    (acc, row) => ({
      cost: acc.cost + (Number(row.usage.cost) || 0),
      promptTokens: acc.promptTokens + (Number(row.usage.prompt_tokens) || 0),
      completionTokens: acc.completionTokens + (Number(row.usage.completion_tokens) || 0),
    }),
    { cost: 0, promptTokens: 0, completionTokens: 0 }
  );

  return { rows, totals };
}

export default function TurnCost({ message }) {
  const [expanded, setExpanded] = useState(false);
  const usage = collectUsage(message);

  if (!usage) return null;

  const { rows, totals } = usage;

  return (
    <div className="turn-cost">
      <button
        className="turn-cost-summary"
        onClick={() => setExpanded(!expanded)}
        title="Token usage and cost for this question"
      >
        <span className="turn-cost-total">{formatCost(totals.cost)}</span>
        <span className="turn-cost-tokens">
          {formatTokens(totals.promptTokens)} in / {formatTokens(totals.completionTokens)} out
        </span>
        <span className="turn-cost-calls">{rows.length} calls</span>
        <span className="turn-cost-caret">{expanded ? '▾' : '▸'}</span>
      </button>

      {expanded && (
        <table className="turn-cost-table">
          <thead>
            <tr>
              <th>Stage</th>
              <th>Model</th>
              <th>In</th>
              <th>Out</th>
              <th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                <td>{row.stage}</td>
                <td>{shortName(row.model)}</td>
                <td>{formatTokens(Number(row.usage.prompt_tokens))}</td>
                <td>{formatTokens(Number(row.usage.completion_tokens))}</td>
                <td>{formatCost(Number(row.usage.cost))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
