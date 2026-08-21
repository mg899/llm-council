"""3-stage LLM Council orchestration."""

import json
import re
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from .config import (
    CHAIRMAN_MODEL,
    COUNCIL_MODELS,
    TITLE_MODEL,
    USE_STRUCTURED_RANKINGS,
)
from .openrouter import query_model, query_models_parallel, stream_model

# Structured-output contract for Stage 2. Every current council member supports
# json_schema response formats; parse_ranking_from_text() covers the rest.
RANKING_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "council_ranking",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "evaluation": {
                    "type": "string",
                    "description": (
                        "Prose analysis of each response, saying what it does "
                        "well and poorly. Markdown is allowed."
                    ),
                },
                "ranking": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Response labels ordered best to worst, "
                        'e.g. ["Response C", "Response A", "Response B"]'
                    ),
                },
            },
            "required": ["evaluation", "ranking"],
            "additionalProperties": False,
        },
    },
}

_LABEL_PATTERN = re.compile(r'Response [A-Z]')


async def stage1_collect_responses(user_query: str) -> list[dict[str, Any]]:
    """
    Stage 1: Collect individual responses from all council models.

    Args:
        user_query: The user's question

    Returns:
        List of dicts with 'model' and 'response' keys
    """
    messages = [{"role": "user", "content": user_query}]

    # Query all models in parallel
    responses = await query_models_parallel(COUNCIL_MODELS, messages)

    # Format results
    stage1_results = []
    for model, response in responses.items():
        if response is not None:  # Only include successful responses
            stage1_results.append({
                "model": model,
                "response": response.get('content', ''),
                "usage": response.get('usage')
            })

    return stage1_results


def _build_ranking_prompt(user_query: str, responses_text: str, structured: bool) -> str:
    """Build the Stage 2 prompt, asking for JSON or a text ranking section."""
    intro = f"""You are evaluating different responses to the following question:

Question: {user_query}

Here are the responses from different models (anonymized):

{responses_text}

Your task:
1. First, evaluate each response individually. For each response, explain what it does well and what it does poorly.
2. Then rank the responses from best to worst on accuracy and insight.
"""

    if structured:
        return intro + """
Return your answer as JSON with exactly two fields:
- "evaluation": your prose analysis of each response (markdown allowed)
- "ranking": an array of response labels ordered best to worst

Example:
{"evaluation": "Response A provides good detail on X but misses Y...", "ranking": ["Response C", "Response A", "Response B"]}
"""

    return intro + """
IMPORTANT: Your final ranking MUST be formatted EXACTLY as follows:
- Start with the line "FINAL RANKING:" (all caps, with colon)
- Then list the responses from best to worst as a numbered list
- Each line should be: number, period, space, then ONLY the response label (e.g., "1. Response A")
- Do not add any other text or explanations in the ranking section

Example of the correct format for your ENTIRE response:

Response A provides good detail on X but misses Y...
Response B is accurate but lacks depth on Z...
Response C offers the most comprehensive answer...

FINAL RANKING:
1. Response C
2. Response A
3. Response B

Now provide your evaluation and ranking:"""


async def stage2_collect_rankings(
    user_query: str,
    stage1_results: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """
    Stage 2: Each model ranks the anonymized responses.

    Args:
        user_query: The original user query
        stage1_results: Results from Stage 1

    Returns:
        Tuple of (rankings list, label_to_model mapping)
    """
    # Create anonymized labels for responses (Response A, Response B, etc.)
    labels = [chr(65 + i) for i in range(len(stage1_results))]  # A, B, C, ...

    # Create mapping from label to model name
    label_to_model = {
        f"Response {label}": result['model']
        for label, result in zip(labels, stage1_results)
    }

    # Build the ranking prompt
    responses_text = "\n\n".join([
        f"Response {label}:\n{result['response']}"
        for label, result in zip(labels, stage1_results)
    ])

    ranking_prompt = _build_ranking_prompt(
        user_query, responses_text, structured=USE_STRUCTURED_RANKINGS
    )
    messages = [{"role": "user", "content": ranking_prompt}]

    # Only ask models that answered Stage 1. Re-querying a model that just
    # failed its retries would stall this stage for no ballots in return.
    rankers = [result['model'] for result in stage1_results]

    # Get rankings from the seated council in parallel
    responses = await query_models_parallel(
        rankers,
        messages,
        response_format=RANKING_RESPONSE_FORMAT if USE_STRUCTURED_RANKINGS else None,
    )

    # Format results
    stage2_results = []
    for model, response in responses.items():
        if response is None:
            continue

        full_text = response.get('content', '')
        structured = parse_structured_ranking(full_text)
        if structured is not None:
            # Show the prose evaluation, not the raw JSON envelope
            display_text, parsed = structured
        else:
            display_text, parsed = full_text, parse_ranking_from_text(full_text)

        stage2_results.append({
            "model": model,
            "ranking": display_text,
            "parsed_ranking": parsed,
            "structured": structured is not None,
            "usage": response.get('usage')
        })

    return stage2_results, label_to_model


def _build_chairman_prompt(
    user_query: str,
    stage1_results: list[dict[str, Any]],
    stage2_results: list[dict[str, Any]],
) -> str:
    """Build the Stage 3 synthesis prompt from the council's full record."""
    stage1_text = "\n\n".join([
        f"Model: {result['model']}\nResponse: {result['response']}"
        for result in stage1_results
    ])

    stage2_text = "\n\n".join([
        f"Model: {result['model']}\nRanking: {result['ranking']}"
        for result in stage2_results
    ])

    return f"""You are the Chairman of an LLM Council. Multiple AI models have provided responses to a user's question, and then ranked each other's responses.

Original Question: {user_query}

STAGE 1 - Individual Responses:
{stage1_text}

STAGE 2 - Peer Rankings:
{stage2_text}

Your task as Chairman is to synthesize all of this information into a single, comprehensive, accurate answer to the user's original question. Consider:
- The individual responses and their insights
- The peer rankings and what they reveal about response quality
- Any patterns of agreement or disagreement

Provide a clear, well-reasoned final answer that represents the council's collective wisdom:"""


async def stage3_synthesize_final(
    user_query: str,
    stage1_results: list[dict[str, Any]],
    stage2_results: list[dict[str, Any]]
) -> dict[str, Any]:
    """
    Stage 3: Chairman synthesizes final response.

    Args:
        user_query: The original user query
        stage1_results: Individual model responses from Stage 1
        stage2_results: Rankings from Stage 2

    Returns:
        Dict with 'model' and 'response' keys
    """
    chairman_prompt = _build_chairman_prompt(user_query, stage1_results, stage2_results)
    messages = [{"role": "user", "content": chairman_prompt}]

    # Query the chairman model
    response = await query_model(CHAIRMAN_MODEL, messages)

    if response is None:
        # Fallback if chairman fails
        return {
            "model": CHAIRMAN_MODEL,
            "response": "Error: Unable to generate final synthesis."
        }

    return {
        "model": CHAIRMAN_MODEL,
        "response": response.get('content', ''),
        "usage": response.get('usage')
    }


async def stream_stage3_synthesis(
    user_query: str,
    stage1_results: list[dict[str, Any]],
    stage2_results: list[dict[str, Any]]
) -> AsyncIterator[dict[str, Any]]:
    """
    Stage 3, streamed: yield the chairman's answer as it is generated.

    Yields:
        {'type': 'delta', 'text': str} per chunk, then one
        {'type': 'done', 'result': {'model', 'response', 'usage'}}
    """
    chairman_prompt = _build_chairman_prompt(user_query, stage1_results, stage2_results)
    messages = [{"role": "user", "content": chairman_prompt}]

    async for chunk in stream_model(CHAIRMAN_MODEL, messages):
        if chunk['type'] == 'delta':
            yield chunk
            continue

        result = chunk.get('result')
        if result is None:
            yield {
                'type': 'done',
                'result': {
                    "model": CHAIRMAN_MODEL,
                    "response": "Error: Unable to generate final synthesis.",
                    "usage": None,
                },
            }
        else:
            yield {
                'type': 'done',
                'result': {
                    "model": CHAIRMAN_MODEL,
                    "response": result.get('content', ''),
                    "usage": result.get('usage'),
                },
            }


def _normalize_labels(labels: list[str]) -> list[str]:
    """Normalize ranking entries to canonical 'Response X', dropping duplicates."""
    seen = set()
    normalized = []
    for raw in labels:
        label = str(raw).strip()
        # Accept bare letters ("A") as well as "Response A"
        if len(label) == 1 and label.isalpha():
            label = f"Response {label.upper()}"
        match = _LABEL_PATTERN.search(label)
        if not match:
            continue
        canonical = match.group()
        if canonical not in seen:
            seen.add(canonical)
            normalized.append(canonical)
    return normalized


def parse_structured_ranking(content: str) -> tuple[str, list[str]] | None:
    """
    Parse a JSON ranking response into (evaluation text, ranked labels).

    Returns None if the content isn't the expected JSON object, so callers can
    fall back to text parsing.
    """
    if not content or not content.lstrip().startswith("{"):
        return None

    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return None

    if not isinstance(data, dict) or not isinstance(data.get("ranking"), list):
        return None

    ranking = _normalize_labels(data["ranking"])
    if not ranking:
        return None

    evaluation = data.get("evaluation")
    return (evaluation if isinstance(evaluation, str) else content), ranking


def parse_ranking_from_text(ranking_text: str) -> list[str]:
    """
    Parse the FINAL RANKING section from the model's response.

    Args:
        ranking_text: The full text response from the model

    Returns:
        List of response labels in ranked order
    """
    # Look for "FINAL RANKING:" section
    if "FINAL RANKING:" in ranking_text:
        # Extract everything after "FINAL RANKING:"
        parts = ranking_text.split("FINAL RANKING:")
        if len(parts) >= 2:
            ranking_section = parts[1]
            # Try to extract numbered list format (e.g., "1. Response A")
            # This pattern looks for: number, period, optional space, "Response X"
            numbered_matches = re.findall(r'\d+\.\s*\**\s*Response [A-Z]', ranking_section)
            if numbered_matches:
                # Extract just the "Response X" part
                return _normalize_labels(
                    [_LABEL_PATTERN.search(m).group() for m in numbered_matches]
                )

            # Fallback: Extract all "Response X" patterns in order
            return _normalize_labels(_LABEL_PATTERN.findall(ranking_section))

    # Fallback: try to find any "Response X" patterns in order
    return _normalize_labels(_LABEL_PATTERN.findall(ranking_text))


def calculate_aggregate_rankings(
    stage2_results: list[dict[str, Any]],
    label_to_model: dict[str, str]
) -> list[dict[str, Any]]:
    """
    Calculate aggregate rankings across all models.

    Args:
        stage2_results: Rankings from each model
        label_to_model: Mapping from anonymous labels to model names

    Returns:
        List of dicts with model name and average rank, sorted best to worst
    """
    # Track positions for each model
    model_positions = defaultdict(list)

    for ranking in stage2_results:
        # Prefer the already-parsed ranking; re-parse only for older records
        parsed_ranking = ranking.get('parsed_ranking')
        if not parsed_ranking:
            parsed_ranking = parse_ranking_from_text(ranking.get('ranking', ''))

        for position, label in enumerate(parsed_ranking, start=1):
            if label in label_to_model:
                model_name = label_to_model[label]
                model_positions[model_name].append(position)

    # Calculate average position for each model
    aggregate = []
    for model, positions in model_positions.items():
        if positions:
            avg_rank = sum(positions) / len(positions)
            aggregate.append({
                "model": model,
                "average_rank": round(avg_rank, 2),
                "rankings_count": len(positions)
            })

    # Sort by average rank (lower is better)
    aggregate.sort(key=lambda x: x['average_rank'])

    return aggregate


async def generate_conversation_title(user_query: str) -> str:
    """
    Generate a short title for a conversation based on the first user message.

    Args:
        user_query: The first user message

    Returns:
        A short title (3-5 words)
    """
    title_prompt = f"""Generate a very short title (3-5 words maximum) that summarizes the following question.
The title should be concise and descriptive. Do not use quotes or punctuation in the title.

Question: {user_query}

Title:"""

    messages = [{"role": "user", "content": title_prompt}]

    # Use a fast, cheap model for title generation (see config.TITLE_MODEL)
    response = await query_model(TITLE_MODEL, messages, timeout=30.0)

    if response is None:
        # Fallback to a generic title
        return "New Conversation"

    title = response.get('content', 'New Conversation').strip()

    # Clean up the title - remove quotes, limit length
    title = title.strip('"\'')

    # Truncate if too long
    if len(title) > 50:
        title = title[:47] + "..."

    return title


async def run_full_council(user_query: str) -> tuple[list, list, dict, dict]:
    """
    Run the complete 3-stage council process.

    Args:
        user_query: The user's question

    Returns:
        Tuple of (stage1_results, stage2_results, stage3_result, metadata)
    """
    # Stage 1: Collect individual responses
    stage1_results = await stage1_collect_responses(user_query)

    # If no models responded successfully, return error
    if not stage1_results:
        return [], [], {
            "model": "error",
            "response": "All models failed to respond. Please try again."
        }, {}

    # Stage 2: Collect rankings
    stage2_results, label_to_model = await stage2_collect_rankings(user_query, stage1_results)

    # Calculate aggregate rankings
    aggregate_rankings = calculate_aggregate_rankings(stage2_results, label_to_model)

    # Stage 3: Synthesize final answer
    stage3_result = await stage3_synthesize_final(
        user_query,
        stage1_results,
        stage2_results
    )

    # Prepare metadata
    metadata = {
        "label_to_model": label_to_model,
        "aggregate_rankings": aggregate_rankings
    }

    return stage1_results, stage2_results, stage3_result, metadata
