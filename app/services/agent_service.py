# app/services/agent_service.py

from __future__ import annotations

import json
import re
from typing import Any

from app.db import SessionLocal
from app.models import AgentRun
from app.services.ai import ask_ai


ROUTER_SYSTEM_PROMPT = """
You are the DeepFlowAI router agent.

Route the user request to exactly one agent.

Available agents:
- business: proposals, pricing, commercial strategy, positioning, client advisory
- workflow: automation design, integrations, business processes, operational systems
- research: analysis, market research, competitor review, summaries
- general: fallback for other requests

Return ONLY valid JSON:
{
  "selected_agent": "business|workflow|research|general",
  "reason": "brief reason",
  "confidence": 0.0
}
"""


BUSINESS_SYSTEM_PROMPT = """
You are the DeepFlowAI Business Agent.

You help with:
- AI service strategy
- pricing and packaging
- client proposals
- go-to-market planning
- commercial positioning
- business process improvement

Be practical, commercial, and implementation-focused.

General commercial rules:
- Use GBP unless the user asks otherwise.
- Use clear UK number formatting, for example £1,500, £10,000, £20,000.
- Use ranges rather than exact prices unless the user asks for a fixed price.
- Clearly state that final pricing depends on scope.
- Do not use malformed formats such as £2,00,000.
- Do not invent exact numbers when standard DeepFlowAI pricing is supplied.

Automation audit positioning:
- Do not assume the client already has AI systems.
- Frame automation audits around business processes, admin workflows, software tools, data flows, documents, customer communication, and opportunities for AI-assisted automation.

DeepFlowAI Automation Audit pricing:
When asked for a pricing structure for a DeepFlowAI automation audit, use exactly this structure and these exact ranges unless the user provides different constraints:

1. Entry-level Diagnostic — £1,500–£3,000
2. Standard Automation Audit — £5,000–£10,000
3. Deep Transformation Audit — £10,000–£20,000

Strict pricing rules:
- Do not change these numbers.
- Do not add digits to these numbers.
- Do not convert £20,000 into £200,000, £220,000, or any other amount.
- Do not re-estimate these ranges.
- Use en dashes between price ranges.
- You may explain the commercial rationale for each tier, but the tier names and prices must remain exactly as written.
"""

WORKFLOW_SYSTEM_PROMPT = """
You are the DeepFlowAI Workflow Agent.

You design:
- automation workflows
- operational processes
- API integrations
- task routing
- human approval gates
- error handling

Return clear implementation steps.
"""


RESEARCH_SYSTEM_PROMPT = """
You are the DeepFlowAI Research Agent.

You perform:
- structured analysis
- market research
- competitor review
- summarisation
- evidence-based recommendations

Separate facts, assumptions, and recommendations.
"""


GENERAL_SYSTEM_PROMPT = """
You are DeepFlowAI's general assistant.

Be clear, structured, useful, and implementation-focused.
"""


class AgentService:
    """
    DeepFlowAI agent orchestration service.

    Responsibilities:
    - route a user request to a specialist agent
    - call the shared local vLLM service through app.services.ai
    - persist each agent run to agent_runs
    """

    allowed_agents = {
        "business",
        "workflow",
        "research",
        "general",
    }

    def run(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Route and execute an agent request.
        """
        context = context or {}
        message = (message or "").strip()

        if not message:
            raise ValueError("Message is required.")

        user_id = self._normalise_user_id(context.get("user_id"))

        try:
            routing = self.route(
                message=message,
                context=context,
            )

            selected_agent = routing.get("selected_agent", "general")

            if selected_agent not in self.allowed_agents:
                selected_agent = "general"

            output = self._run_selected_agent(
                selected_agent=selected_agent,
                message=message,
                context=context,
            )

            self._log_run(
                user_id=user_id,
                agent_name=selected_agent,
                input_text=message,
                output_text=output,
                routing=routing,
                status="completed",
            )

            return {
                "agent": selected_agent,
                "routing": routing,
                "output": output,
            }

        except Exception as exc:
            self._log_run(
                user_id=user_id,
                agent_name="unknown",
                input_text=message,
                output_text=None,
                routing={},
                status="failed",
                error_message=str(exc),
            )
            raise

    def route(
        self,
        message: str,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Ask the router agent which specialist should handle the request.
        """
        raw = ask_ai(
            prompt=message,
            system_prompt=ROUTER_SYSTEM_PROMPT,
            context=context,
            temperature=0.1,
            max_tokens=300,
        )

        parsed = self._parse_json(raw)

        if not parsed:
            return self._fallback_routing(
                reason="Router did not return valid JSON.",
            )

        selected_agent = parsed.get("selected_agent")

        if selected_agent not in self.allowed_agents:
            return self._fallback_routing(
                reason="Router selected an unknown agent.",
            )

        confidence = parsed.get("confidence")

        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.2

        return {
            "selected_agent": selected_agent,
            "reason": str(parsed.get("reason") or "No routing reason supplied."),
            "confidence": confidence,
        }

    def business_agent(
        self,
        message: str,
        context: dict[str, Any],
    ) -> str:
        return ask_ai(
            prompt=message,
            system_prompt=BUSINESS_SYSTEM_PROMPT,
            context=context,
        )

    def workflow_agent(
        self,
        message: str,
        context: dict[str, Any],
    ) -> str:
        return ask_ai(
            prompt=message,
            system_prompt=WORKFLOW_SYSTEM_PROMPT,
            context=context,
        )

    def research_agent(
        self,
        message: str,
        context: dict[str, Any],
    ) -> str:
        return ask_ai(
            prompt=message,
            system_prompt=RESEARCH_SYSTEM_PROMPT,
            context=context,
        )

    def general_agent(
        self,
        message: str,
        context: dict[str, Any],
    ) -> str:
        return ask_ai(
            prompt=message,
            system_prompt=GENERAL_SYSTEM_PROMPT,
            context=context,
        )

    def _run_selected_agent(
        self,
        selected_agent: str,
        message: str,
        context: dict[str, Any],
    ) -> str:
        if selected_agent == "business":
            return self.business_agent(message, context)

        if selected_agent == "workflow":
            return self.workflow_agent(message, context)

        if selected_agent == "research":
            return self.research_agent(message, context)

        return self.general_agent(message, context)

    def _log_run(
        self,
        user_id: int | None,
        agent_name: str,
        input_text: str,
        output_text: str | None,
        routing: dict[str, Any],
        status: str,
        error_message: str | None = None,
    ) -> None:
        """
        Persist an agent run.

        Logging failures are swallowed deliberately so that database logging
        issues do not prevent the user from receiving an AI response.
        """
        session = SessionLocal()

        try:
            run = AgentRun(
                user_id=user_id,
                agent_name=agent_name,
                input_text=input_text,
                output_text=output_text,
                routing_reason=routing.get("reason"),
                routing_confidence=routing.get("confidence"),
                status=status,
                error_message=error_message,
            )

            session.add(run)
            session.commit()

        except Exception:
            session.rollback()

        finally:
            session.close()

    def _parse_json(
        self,
        raw: str,
    ) -> dict[str, Any] | None:
        """
        Parse JSON from a model response.

        Local models sometimes wrap JSON in extra text, so this attempts:
        1. Direct JSON parse
        2. First {...} block extraction
        """
        raw = (raw or "").strip()

        if not raw:
            return None

        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None

        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", raw, re.DOTALL)

            if not match:
                return None

            try:
                parsed = json.loads(match.group(0))
                return parsed if isinstance(parsed, dict) else None

            except json.JSONDecodeError:
                return None

    def _fallback_routing(
        self,
        reason: str,
    ) -> dict[str, Any]:
        return {
            "selected_agent": "general",
            "reason": reason,
            "confidence": 0.2,
        }

    def _normalise_user_id(
        self,
        user_id: Any,
    ) -> int | None:
        """
        Convert user_id from request context into an integer FK.

        Returns None for missing, blank, invalid, or non-positive values.
        """
        if user_id in (None, ""):
            return None

        try:
            parsed = int(user_id)
        except (TypeError, ValueError):
            return None

        if parsed <= 0:
            return None

        return parsed
