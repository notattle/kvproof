"""Writes the reference answers with Hugging Face's own code. No build and no test runs it, and it needs torch and transformers:

    python make.py MODEL_FOLDER OUTPUT_FOLDER

- tokens.txt: a text in hexadecimal UTF-8, a tab, and its token numbers.
- steps.txt: for each prompt, a line `prompt` with its token numbers. Then for each of 64 steps, the
  likeliest token, and the five best tokens with their scores.
"""

import random
import sys

import torch
from tokenizers import Tokenizer
from transformers import AutoModelForCausalLM

folder, out = sys.argv[1:3]
tokenizer = Tokenizer.from_file(f"{folder}/tokenizer.json")

TEXTS = """Hello, world!
I'm sure they'll say we've won, but it isn't what you'd think.
  two spaces  between   words and at the end  
\ttabs\tand\r\nWindows lines\r\n\r\n
It cost $1,234.56 on 2026-12-29 at 09:41, or 50% less.
Der Fluß fließt über die Straße nach Köln.
Où est la bibliothèque ? Ça va très bien, merci.
El niño comió piñas en la mañana.
Привет, как дела? Всё хорошо.
Γειά σου Κόσμε, τι κάνεις;
你好，世界！今天天气很好。
こんにちは、世界。カタカナとひらがな。
안녕하세요, 세계! 오늘은 날씨가 좋네요.
नमस्ते दुनिया, आप कैसे हैं? १२३
สวัสดีชาวโลก วันนี้อากาศดี
مرحبا بالعالم، كيف حالك؟ ١٢٣
שלום עולם, מה שלומך?
வணக்கம் உலகம்
😀 😂🤣 ❤️ 👩‍👩‍👧‍👦 🇩🇪 👍🏽
x² + y₃ = ½ and Ⅷ is a Roman number ①
fn main() { println!("{}", a[i] << 2); } // done
def f(x):\n    return {k: v for k, v in x.items() if v != None}
<div class="a">&nbsp;</div><!-- note -->
SELECT * FROM users WHERE id = 42 AND name LIKE '%ana%';
https://example.com/a?b=c&d=%20#top
e\u0301 and \u00e9, a\u00a0b, zero\u200bwidth, \u2028line
''quotes'' 'S 'T 'LL don'T
CamelCaseWords and snake_case_words and SHOUTING
aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
...!!!???---***___+++===""".split("\n")
TEXTS = [t.replace("\\n", "\n").replace("\\t", "\t") for t in TEXTS]
rng = random.Random(4)
alphabet = "".join(TEXTS)
pieces = [w for t in TEXTS for w in t.split(" ")]
while len(TEXTS) < 400:
    if len(TEXTS) % 2:
        TEXTS.append("".join(rng.choice(alphabet) for _ in range(rng.randint(1, 60))))
    else:
        TEXTS.append(rng.choice([" ", "  ", "\n"]).join(rng.choice(pieces) for _ in range(rng.randint(1, 20))))
with open(f"{out}/tokens.txt", "w") as file:
    for text in TEXTS:
        ids = tokenizer.encode(text, add_special_tokens=False).ids
        file.write(text.encode().hex() + "\t" + " ".join(map(str, ids)) + "\n")

SYSTEM = "You are a helpful AI assistant named SmolLM, trained by Hugging Face"
QUESTIONS = [
    "What is the capital of France?",
    "Write a short poem about the sea.",
    "Explain what a cache is to a child.",
    "Give me three names for a cat.",
    "What is 12 plus 30?",
    "Translate 'good morning' to Spanish.",
    "Write a Python function that adds two numbers.",
    "Why is the sky blue?",
    "Tell me a story about a dragon and a farmer.",
    "How do I boil an egg?",
]
model = AutoModelForCausalLM.from_pretrained(folder, dtype=torch.float32)
model.eval()
with open(f"{out}/steps.txt", "w") as file, torch.no_grad():
    for question in QUESTIONS:
        text = (
            f"<|im_start|>system\n{SYSTEM}<|im_end|>\n"
            f"<|im_start|>user\n{question}<|im_end|>\n<|im_start|>assistant\n"
        )
        ids = tokenizer.encode(text, add_special_tokens=False).ids
        file.write("prompt " + " ".join(map(str, ids)) + "\n")
        result = model(torch.tensor([ids]), use_cache=True)
        for _ in range(64):
            best = torch.topk(result.logits[0, -1], 5)
            token = int(best.indices[0])
            row = " ".join(f"{int(i)}:{float(s):.6f}" for i, s in zip(best.indices, best.values))
            file.write(f"{token} {row}\n")
            result = model(torch.tensor([[token]]), past_key_values=result.past_key_values, use_cache=True)
