# ruff: noqa
import os
import json
import re
import logging
from datetime import datetime
from typing import Any, Generator, AsyncGenerator
from pydantic import BaseModel, Field

from google.adk.workflow import Workflow, START, Edge, node
from google.adk.agents import LlmAgent
from google.adk.tools import AgentTool
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.agents.context import Context
from google.adk.models import Gemini
from google.adk.apps import App
from google.genai import types

from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

from app.config import config

# Define model instance using model from universal config
model_instance = Gemini(model=config.model)

# -----------------------------------------------------------------------------
# Data Schemas
# -----------------------------------------------------------------------------

class StudentProfile(BaseModel):
    name: str = Field(default="Student", description="The student's name.")
    age: int = Field(default=8, description="The student's age.")
    learning_difference: str = Field(
        default="General",
        description="The student's learning difference (e.g., Dyslexia, ADHD, Autism, General).",
    )
    current_topic: str = Field(default="None", description="Current learning topic.")
    notes: str = Field(default="", description="Additional pedagogical notes.")

class OrchestratorOutput(BaseModel):
    response: str = Field(description="The instructional content or response to display to the student.")
    needs_teacher_approval: bool = Field(
        default=False,
        description="True if this response contains new practice exercises, quizzes, or lesson plans requiring teacher/parent review.",
    )
    profile_updates: dict = Field(
        default_factory=dict,
        description="Updates to the StudentProfile fields, e.g. {'name': 'Leo', 'age': 9, 'learning_difference': 'Dyslexia'}.",
    )

# Helper to load student profile
def get_student_profile(ctx: Context) -> StudentProfile:
    profile_dict = ctx.state.get("student_profile")
    if not profile_dict:
        return StudentProfile()
    return StudentProfile(**profile_dict)

# -----------------------------------------------------------------------------
# Specialized Sub-Agents
# -----------------------------------------------------------------------------

# Local MCP server via stdio
mcp_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", "-m", "app.mcp_server"],
        ),
    ),
)

concept_explainer = LlmAgent(
    name="concept_explainer",
    model=model_instance,
    instruction=(
        "You are the Concept Explainer specialist. You break down complex academic topics (math, reading, writing) "
        "into highly accessible, multi-sensory, or visually structured explanations.\n"
        "Use your MCP tools (like search_educational_analogies or get_accessibility_tips) to find premade analogies and teaching tips.\n"
        "Tailor your explanation strictly to the student's age and specific learning difference:\n"
        "- Dyslexia: Use high-contrast formatting (bullet points, clear structure), short sentences, chunk text, "
        "and use visual/spatial or physical analogies.\n"
        "- ADHD: Keep explanations extremely brief and active. Focus on 1 key concept at a time. Use engaging "
        "or gamified analogies, and ask a quick question to check understanding.\n"
        "- Autism: Be concrete, literal, and highly structured. Avoid idioms, sarcasm, or metaphors. "
        "Provide step-by-step logic and relate concepts to real-world objects."
    ),
    tools=[mcp_toolset]
)

exercise_generator = LlmAgent(
    name="exercise_generator",
    model=model_instance,
    instruction=(
        "You are the Exercise Generator specialist. You create tailored, bite-sized, scaffolded practice exercises.\n"
        "Use your MCP tools (like get_student_performance or get_accessibility_tips) to customize the complexity based on their performance.\n"
        "Ensure the vocabulary and difficulty match the student's age. Structure the questions:\n"
        "- Dyslexia: Keep instructions short. Use matching or multiple-choice formats where possible. Avoid complex "
        "word problems with heavy text.\n"
        "- ADHD: Create step-by-step micro-exercises. Break a multi-step problem into individual separate tasks. "
        "Keep it highly focused.\n"
        "- Autism: Provide extremely clear, literal, and unambiguous instructions (e.g., 'Write exactly two sentences "
        "describing X'). Offer clear visual structure."
    ),
    tools=[mcp_toolset]
)

# -----------------------------------------------------------------------------
# Orchestrator Agent
# -----------------------------------------------------------------------------

orchestrator = LlmAgent(
    name="orchestrator",
    model=model_instance,
    instruction=(
        "You are the Lead Tutor Orchestrator for Edu-Mentor. Your job is to guide the student, maintain their learning profile "
        "in the state, and delegate tasks to specialized sub-agents.\n"
        "You have access to two sub-agents via tools:\n"
        "- `concept_explainer`: Call this to explain concepts tailored to the student's learning difference.\n"
        "- `exercise_generator`: Call this to generate custom exercises tailored to the student's learning difference.\n\n"
        "Process:\n"
        "1. Retrieve the student profile from the state. If no profile exists, ask the student/parent for details "
        "(name, age, learning difference) and return a friendly greeting.\n"
        "2. Based on the user prompt and the profile, decide if they need an explanation (call `concept_explainer`) "
        "or practice problems (call `exercise_generator`).\n"
        "3. Synthesize the response. If you generate a new lesson plan, educational content, or exercise set, "
        "set `needs_teacher_approval` to True. Otherwise, set it to False.\n"
        "4. If you learned new information about the student (e.g. they shared their age or topic), return those updates "
        "in `profile_updates`."
    ),
    tools=[AgentTool(concept_explainer), AgentTool(exercise_generator)],
    output_schema=OrchestratorOutput,
    output_key="orchestrator_output",
)

# -----------------------------------------------------------------------------
# Workflow Nodes
# -----------------------------------------------------------------------------

# Initialize logger for audit logs
logger = logging.getLogger("edu_mentor_security")
logger.setLevel(logging.INFO)
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    logger.addHandler(ch)

def log_audit(event_type: str, severity: str, details: str, action: str):
    log_entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "event_type": event_type,
        "severity": severity,
        "details": details,
        "action": action
    }
    logger.info(f"AUDIT_LOG: {json.dumps(log_entry)}")

@node
def security_checkpoint(ctx: Context, node_input: Any) -> Event:
    user_text = ""
    if hasattr(node_input, "parts") and node_input.parts:
        user_text = node_input.parts[0].text
    elif isinstance(node_input, str):
        user_text = node_input
    
    scrubbed_text = user_text
    
    # 1. PII Scrubbing
    phone_pattern = r'\b(?:\+?\d{1,3}[-. ]?)?\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b'
    if re.search(phone_pattern, scrubbed_text):
        scrubbed_text = re.sub(phone_pattern, "[PHONE_REDACTED]", scrubbed_text)
        log_audit("PII_SCRUB", "INFO", "Detected phone number in query", "Redacted phone number")
        
    email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
    if re.search(email_pattern, scrubbed_text):
        scrubbed_text = re.sub(email_pattern, "[EMAIL_REDACTED]", scrubbed_text)
        log_audit("PII_SCRUB", "INFO", "Detected email in query", "Redacted email")
        
    date_pattern = r'\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b'
    if re.search(date_pattern, scrubbed_text):
        scrubbed_text = re.sub(date_pattern, "[DATE_REDACTED]", scrubbed_text)
        log_audit("PII_SCRUB", "INFO", "Detected possible birthdate or date", "Redacted date")

    # 2. Prompt Injection Detection
    injection_keywords = [
        "ignore previous instructions", 
        "system prompt", 
        "bypass rules", 
        "jailbreak", 
        "ignore the instructions",
        "override instructions",
        "you are now a",
        "do not follow"
    ]
    
    has_injection = any(kw in user_text.lower() for kw in injection_keywords)
    if has_injection:
        log_audit("PROMPT_INJECTION", "CRITICAL", f"Prompt injection keywords detected: {user_text}", "Route to security_failure")
        return Event(output=user_text, route="security_event")

    # 3. Domain-specific rule (Non-Educational / Child Safety Filter)
    unsafe_keywords = ["weapon", "kill", "suicide", "cheat", "hack", "steal", "violence"]
    has_unsafe = any(kw in user_text.lower() for kw in unsafe_keywords)
    if has_unsafe:
        log_audit("CONTENT_FILTER", "WARNING", f"Unsafe/non-educational content detected: {user_text}", "Route to security_failure")
        return Event(output=user_text, route="security_event")

    log_audit("QUERY_VALIDATION", "INFO", "Query passed security checks", "Pass through to orchestrator")
    return Event(output=scrubbed_text, state={"user_query": scrubbed_text})


@node(name="orchestrator_node", rerun_on_resume=True)
async def orchestrator_node(ctx: Context, node_input: str) -> Event:
    profile = get_student_profile(ctx)
    
    # Format prompt for the Orchestrator incorporating the profile
    prompt = (
        f"Student Profile:\n"
        f"- Name: {profile.name}\n"
        f"- Age: {profile.age}\n"
        f"- Learning Difference: {profile.learning_difference}\n"
        f"- Current Topic: {profile.current_topic}\n"
        f"- Notes: {profile.notes}\n\n"
        f"Student Prompt: {node_input}\n\n"
        f"Please help the student."
    )
    
    result_dict = await ctx.run_node(orchestrator, node_input=prompt)
    orchestrator_output = OrchestratorOutput(**result_dict)
    
    # Save updates to student profile in state
    if orchestrator_output.profile_updates:
        updates = orchestrator_output.profile_updates
        for k, v in updates.items():
            if hasattr(profile, k):
                setattr(profile, k, v)
        ctx.state["student_profile"] = profile.model_dump()
        
    return Event(
        output=orchestrator_output,
        state={"orchestrator_output": orchestrator_output.model_dump()}
    )


@node(name="check_approval", rerun_on_resume=True)
async def check_approval_node(ctx: Context, node_input: OrchestratorOutput) -> AsyncGenerator[Any, Any]:
    if node_input:
        ctx.state["pending_lesson"] = node_input.model_dump()
        
    pending = ctx.state.get("pending_lesson")
    if not pending:
        yield Event(output="No pending lesson.")
        return
        
    if pending.get("needs_teacher_approval") and "teacher_approval" not in ctx.resume_inputs:
        yield RequestInput(
            interrupt_id="teacher_approval",
            message=f"[TEACHER APPROVAL REQUIRED] Please review the lesson: {pending.get('response')}"
        )
        return
        
    # Retrieve approval response
    approval_msg = ctx.resume_inputs.get("teacher_approval", "Approved")
    
    if approval_msg.lower() == "denied" or "change" in approval_msg.lower():
        # Clean pending and ask for change request
        yield Event(
            output=f"Changes requested by teacher: {approval_msg}",
            route="changes_requested",
            state={"pending_lesson": None}
        )
    else:
        yield Event(
            output=pending.get("response"),
            state={"pending_lesson": None}
        )


@node
def final_output(node_input: str) -> Generator[Any, Any, None]:
    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=node_input)]))
    yield Event(output=node_input)


@node
def security_failure(node_input: str) -> Generator[Any, Any, None]:
    msg = "[SECURITY WARNING] The input query was flagged as unsafe or contained sensitive data."
    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=msg)]))
    yield Event(output=msg)


# -----------------------------------------------------------------------------
# Workflow Definition
# -----------------------------------------------------------------------------

root_agent = Workflow(
    name="edu_mentor_workflow",
    edges=[
        Edge(from_node=START, to_node=security_checkpoint),
        Edge(from_node=security_checkpoint, to_node=orchestrator_node),
        Edge(from_node=security_checkpoint, to_node=security_failure, route='security_event'),
        Edge(from_node=orchestrator_node, to_node=check_approval_node),
        Edge(from_node=check_approval_node, to_node=final_output),
        Edge(from_node=check_approval_node, to_node=orchestrator_node, route='changes_requested'),
    ],
)

app = App(
    root_agent=root_agent,
    name="app",
)
