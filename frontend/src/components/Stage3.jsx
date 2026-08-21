import ReactMarkdown from 'react-markdown';
import './Stage3.css';

export default function Stage3({ finalResponse }) {
  if (!finalResponse) {
    return null;
  }

  const { model, response, streaming } = finalResponse;

  return (
    <div className="stage stage3">
      <h3 className="stage-title">Stage 3: Final Council Answer</h3>
      <div className="final-response">
        <div className="chairman-label">
          Chairman: {model?.split('/')[1] || model}
        </div>
        <div className="final-text markdown-content">
          <ReactMarkdown>{response}</ReactMarkdown>
          {streaming && <span className="streaming-caret" aria-hidden="true" />}
        </div>
      </div>
    </div>
  );
}
