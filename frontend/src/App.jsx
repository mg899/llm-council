import { useState, useEffect } from 'react';
import Sidebar from './components/Sidebar';
import ChatInterface from './components/ChatInterface';
import { api } from './api';
import './App.css';

const EMPTY_LOADING = { stage1: false, stage2: false, stage3: false };

function App() {
  const [conversations, setConversations] = useState([]);
  const [currentConversationId, setCurrentConversationId] = useState(null);
  const [currentConversation, setCurrentConversation] = useState(null);
  const [councilConfig, setCouncilConfig] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  const loadConversations = async () => {
    try {
      const convs = await api.listConversations();
      setConversations(convs);
    } catch (error) {
      console.error('Failed to load conversations:', error);
    }
  };

  const loadConversation = async (id) => {
    try {
      const conv = await api.getConversation(id);
      setCurrentConversation(conv);
    } catch (error) {
      console.error('Failed to load conversation:', error);
    }
  };

  // Load the conversation list and active council once on mount
  useEffect(() => {
    loadConversations();
    api.getConfig().then(setCouncilConfig).catch((error) => {
      console.error('Failed to load council config:', error);
    });
  }, []);

  const handleNewConversation = async () => {
    try {
      const newConv = await api.createConversation();
      setConversations([
        {
          id: newConv.id,
          created_at: newConv.created_at,
          title: newConv.title,
          message_count: 0,
        },
        ...conversations,
      ]);
      setCurrentConversationId(newConv.id);
      // The API returns the full (empty) conversation, no refetch needed
      setCurrentConversation(newConv);
    } catch (error) {
      console.error('Failed to create conversation:', error);
    }
  };

  const handleSelectConversation = (id) => {
    setCurrentConversationId(id);
    loadConversation(id);
  };

  // Immutably merge fields into the last (in-flight assistant) message
  const updateLastMessage = (update) => {
    setCurrentConversation((prev) => {
      const messages = [...prev.messages];
      const lastMsg = messages[messages.length - 1];
      messages[messages.length - 1] = { ...lastMsg, ...update(lastMsg) };
      return { ...prev, messages };
    });
  };

  const handleSendMessage = async (content) => {
    if (!currentConversationId) return;

    setIsLoading(true);
    try {
      // Optimistically add user message to UI
      const userMessage = { role: 'user', content };
      setCurrentConversation((prev) => ({
        ...prev,
        messages: [...prev.messages, userMessage],
      }));

      // Create a partial assistant message that will be updated progressively
      const assistantMessage = {
        role: 'assistant',
        stage1: null,
        stage2: null,
        stage3: null,
        metadata: null,
        error: null,
        loading: { ...EMPTY_LOADING },
      };

      // Add the partial assistant message
      setCurrentConversation((prev) => ({
        ...prev,
        messages: [...prev.messages, assistantMessage],
      }));

      // Send message with streaming
      await api.sendMessageStream(currentConversationId, content, (eventType, event) => {
        switch (eventType) {
          case 'stage1_start':
            updateLastMessage((msg) => ({
              loading: { ...msg.loading, stage1: true },
            }));
            break;

          case 'stage1_complete':
            updateLastMessage((msg) => ({
              stage1: event.data,
              loading: { ...msg.loading, stage1: false },
            }));
            break;

          case 'stage2_start':
            updateLastMessage((msg) => ({
              loading: { ...msg.loading, stage2: true },
            }));
            break;

          case 'stage2_complete':
            updateLastMessage((msg) => ({
              stage2: event.data,
              metadata: event.metadata,
              loading: { ...msg.loading, stage2: false },
            }));
            break;

          case 'stage3_start':
            updateLastMessage((msg) => ({
              stage3: { model: event.model, response: '', streaming: true },
              loading: { ...msg.loading, stage3: true },
            }));
            break;

          case 'stage3_delta':
            // Append streamed text; the spinner gives way to live output
            updateLastMessage((msg) => ({
              stage3: {
                model: msg.stage3?.model,
                response: (msg.stage3?.response || '') + event.text,
                streaming: true,
              },
              loading: { ...msg.loading, stage3: false },
            }));
            break;

          case 'stage3_complete':
            updateLastMessage((msg) => ({
              stage3: event.data,
              loading: { ...msg.loading, stage3: false },
            }));
            break;

          case 'title_complete':
            // Reload conversations to get updated title
            loadConversations();
            break;

          case 'complete':
            // Stream complete, reload conversations list
            loadConversations();
            setIsLoading(false);
            break;

          case 'error':
            console.error('Stream error:', event.message);
            updateLastMessage(() => ({
              error: event.message,
              loading: { ...EMPTY_LOADING },
            }));
            setIsLoading(false);
            break;

          default:
            console.log('Unknown event type:', eventType);
        }
      });
    } catch (error) {
      console.error('Failed to send message:', error);
      // Surface the failure on the pending assistant message
      updateLastMessage(() => ({
        error: error.message || 'Request failed',
        loading: { ...EMPTY_LOADING },
      }));
      setIsLoading(false);
    }
  };

  return (
    <div className="app">
      <Sidebar
        conversations={conversations}
        currentConversationId={currentConversationId}
        onSelectConversation={handleSelectConversation}
        onNewConversation={handleNewConversation}
      />
      <ChatInterface
        conversation={currentConversation}
        councilConfig={councilConfig}
        onSendMessage={handleSendMessage}
        isLoading={isLoading}
      />
    </div>
  );
}

export default App;
