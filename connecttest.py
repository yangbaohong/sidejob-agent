# Haiku への最小疎通テスト
import anthropic
from dotenv import load_dotenv

load_dotenv()
client = anthropic.Anthropic()
msg = client.messages.create(
    model="claude-sonnet-5-5",
    max_tokens=64,
    messages=[{"role": "user", "content": "「接続OK」とだけ返してください"}],
)
print(msg.content[0].text)