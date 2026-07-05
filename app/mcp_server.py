import os
import json
from mcp.server.fastmcp import FastMCP

# Instantiate FastMCP server
mcp = FastMCP("EduMentorMCP")

DB_FILE = "edu_db.json"

def _load_db():
    if not os.path.exists(DB_FILE):
        return {
            "lessons": [],
            "analogies": {
                "fractions": "Imagine a pizza cut into slices. If you have 4 slices, and eat 2, you ate 2/4 (half) of the pizza.",
                "gravity": "Think of space like a soft trampoline. If you place a heavy bowling ball (the Sun) on it, it creates a dip. A smaller marble (the Earth) will roll around the dip."
            },
            "performance": {
                "default": {"completed_tasks": 5, "accuracy": 85, "level": "Grade 3"}
            }
        }
    try:
        with open(DB_FILE, "r") as f:
            return json.load(f)
    except:
        return {}

def _save_db(data):
    with open(DB_FILE, "w") as f:
        json.dump(data, f, indent=2)

@mcp.tool()
def get_accessibility_tips(learning_difference: str) -> str:
    """Get evidence-based strategy tips for teaching a student with a specific learning difference.
    
    Args:
        learning_difference: The learning difference category (e.g., 'Dyslexia', 'ADHD', 'Autism').
    """
    diff = learning_difference.lower()
    if "dyslexia" in diff:
        return (
            "- Break reading into short chunks.\n"
            "- Use dyslexia-friendly visual layout (large spacing, high contrast).\n"
            "- Focus on phonological awareness and multi-sensory association (e.g., drawing letters in sand)."
        )
    elif "adhd" in diff:
        return (
            "- Structure lessons into 5-minute micro-tasks.\n"
            "- Use immediate feedback loops and game-like checkpoints.\n"
            "- Limit visual and text clutter on the screen; stick to 1 topic."
        )
    elif "autism" in diff:
        return (
            "- Use direct, literal language; avoid figures of speech, idioms, or sarcasm.\n"
            "- Give visual schedules and clear step-by-step instructions.\n"
            "- Keep tasks predictable and utilize the student's specific topics of interest."
        )
    return "Provide clear, structured, and patient guidance adapted to the student's needs."

@mcp.tool()
def save_lesson_history(student_name: str, topic: str, content: str) -> str:
    """Log a generated lesson or explanation for a student into the history file.
    
    Args:
        student_name: The name of the student.
        topic: The topic of the lesson (e.g., 'Fractions').
        content: The generated explanation or content.
    """
    db = _load_db()
    lesson = {
        "student": student_name,
        "topic": topic,
        "content": content,
        "timestamp": "2026-07-05T21:00:00"
    }
    db.setdefault("lessons", []).append(lesson)
    _save_db(db)
    return f"Successfully saved lesson history for {student_name} on topic '{topic}'."

@mcp.tool()
def search_educational_analogies(concept: str) -> str:
    """Search for premade, proven analogies for a complex concept.
    
    Args:
        concept: The subject concept to search for (e.g., 'fractions', 'gravity').
    """
    db = _load_db()
    analogies = db.get("analogies", {})
    concept_key = concept.lower().strip()
    for key, value in analogies.items():
        if key in concept_key or concept_key in key:
            return f"Analogy for '{key}': {value}"
    return f"No pre-made analogy found for '{concept}'. Try generating a visual analogy yourself."

@mcp.tool()
def get_student_performance(student_name: str) -> str:
    """Retrieve tracking metrics and performance indicators for a student's profile.
    
    Args:
        student_name: The name of the student.
    """
    db = _load_db()
    perf = db.get("performance", {})
    student_key = student_name.lower().strip()
    data = perf.get(student_key, perf.get("default"))
    return f"Performance for {student_name}: Completed tasks: {data['completed_tasks']}, Accuracy: {data['accuracy']}%, Level: {data['level']}"

if __name__ == "__main__":
    mcp.run()
