import os
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

client = Groq(
    api_key=os.getenv("GROQ_API_KEY")
)


def llm(
    prompt: str,
    system_prompt: str = "You are a helpful assistant.",
    model: str = "openai/gpt-oss-20b"
) -> str:

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ],
        temperature=0.7
    )

    return response.choices[0].message.content



def analyze_drug_interaction(prompt, drugs):
    system_prompt = f"You are a medical assistant agent. From the input text, generate a human readeble easy to understand for all, Drug Drug Interaction one line summary only for these drugs(ignore other drugs): {drugs}:"

    response = llm(
        prompt=prompt,
        system_prompt=system_prompt
    )

    return response