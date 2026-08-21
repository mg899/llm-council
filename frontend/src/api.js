/**
 * API client for the LLM Council backend.
 *
 * Requests go to relative /api paths, which the Vite dev server proxies to the
 * backend (see vite.config.js). Set VITE_API_BASE to talk to a backend
 * directly, e.g. VITE_API_BASE=http://127.0.0.1:8001.
 */

const API_BASE = import.meta.env.VITE_API_BASE || '';

async function request(path, options) {
  const response = await fetch(`${API_BASE}${path}`, options);
  if (!response.ok) {
    throw new Error(`${options?.method || 'GET'} ${path} failed (${response.status})`);
  }
  return response;
}

const jsonPost = (body) => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export const api = {
  /**
   * Get the active council configuration (models, chairman).
   */
  async getConfig() {
    const response = await request('/api/config');
    return response.json();
  },

  /**
   * List all conversations.
   */
  async listConversations() {
    const response = await request('/api/conversations');
    return response.json();
  },

  /**
   * Create a new conversation.
   */
  async createConversation() {
    const response = await request('/api/conversations', jsonPost({}));
    return response.json();
  },

  /**
   * Get a specific conversation.
   */
  async getConversation(conversationId) {
    const response = await request(`/api/conversations/${conversationId}`);
    return response.json();
  },

  /**
   * Send a message and wait for the whole council run to finish.
   */
  async sendMessage(conversationId, content) {
    const response = await request(
      `/api/conversations/${conversationId}/message`,
      jsonPost({ content })
    );
    return response.json();
  },

  /**
   * Send a message and receive streaming updates.
   * @param {string} conversationId - The conversation ID
   * @param {string} content - The message content
   * @param {function} onEvent - Callback function for each event: (eventType, data) => void
   * @returns {Promise<void>}
   */
  async sendMessageStream(conversationId, content, onEvent) {
    const response = await request(
      `/api/conversations/${conversationId}/message/stream`,
      jsonPost({ content })
    );

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    // Events can arrive split across network chunks, so buffer partial lines
    // between reads instead of parsing each chunk independently.
    let buffer = '';

    const handleLine = (line) => {
      if (line.startsWith('data: ')) {
        const data = line.slice(6);
        try {
          const event = JSON.parse(data);
          onEvent(event.type, event);
        } catch (e) {
          console.error('Failed to parse SSE event:', e);
        }
      }
    };

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      const lines = buffer.split('\n');
      buffer = lines.pop(); // keep the trailing partial line for the next chunk

      for (const line of lines) {
        handleLine(line);
      }
    }

    // Flush whatever remains after the stream ends
    buffer += decoder.decode();
    if (buffer) {
      handleLine(buffer);
    }
  },
};
