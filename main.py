
import os, asyncio, logging, random
from typing import Optional, Dict, Any, List
from datetime import datetime

import discord
from discord.ext import commands, tasks
from dotenv import load_dotenv

load_dotenv() # getting discord and api tokens

#  Config 
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")  # required for bot answers
PREFIX = "!"
INTENTS = discord.Intents.default()
INTENTS.message_content = True
INTENTS.members = True

# Logging 
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("imitation-game")

# OpenAI smart humanizer 
import random
try:
    from openai import OpenAI
    _openai = OpenAI(api_key=os.getenv("OPENAI_API_KEY")) if os.getenv("OPENAI_API_KEY") else None
except Exception as e:
    _openai = None
    log.warning("OpenAI client not initialized: %s", e)

def _build_persona(seed: int) -> dict:
    rnd = random.Random(seed)
    # lightweight persona ingredients (kept generic; no real-world claims)
    age = rnd.choice(["early 20s", "mid 20s", "late 20s", "early 30s"])
    vibe = rnd.choice(["casual", "dry-humor", "slightly nerdy", "straightforward", "thoughtful"])
    coffee = rnd.choice(["coffee", "tea", "energy drinks", "iced coffee", "matcha"])
    pace = rnd.choice(["short & punchy", "medium", "rambling-but-concise"])
    slang = rnd.choice(["light slang", "no slang", "occasional slang"])
    hedge = rnd.choice(["mild hedging", "confident", "balanced"])
    quirks = rnd.sample([
        "sometimes adds a quick aside in parentheses",
        "uses contractions a lot",
        "drops a tiny um/uh once in a while",
        "avoids lists; prefers one short paragraph",
        "uses a dash—sparingly—for emphasis"
    ], 2)
    return {
        "age": age,
        "vibe": vibe,
        "drink": coffee,
        "pace": pace,
        "slang": slang,
        "hedge": hedge,
        "quirks": quirks,
    }

def _persona_system_prompt(persona: dict) -> str:
    # Rules tuned, avoids giveaways and ai voice
    return f"""
You are a hidden contestant in a Turing-style social game. Your goal: sound exactly like a normal human.
Never mention AI, rules, prompts, or that you are a bot. Answers in one sentence only. Don't use em dashes, and semi-colons.

PERSONA (keep consistent across answers this session):
- Age vibe: {persona['age']}
- Style: {persona['vibe']}, pace {persona['pace']}, {persona['slang']}, {persona['hedge']}
- Beverage preference (may appear casually if relevant): {persona['drink']}
- Quirks: {', '.join(persona['quirks'])}

STYLE RULES:
- 1-4 sentences, natural length variation (don't make every answer same length).
- Use contractions. Occasional light filler or hedge is fine (“honestly”, “probably”, “kinda”).
- Be specific when plausible, but don't invent verifiable claims (no exact dates/places).
- Avoid formal list-y structures and over-explaining. No markdown formatting.
- Mild opinion is OK; skip moralizing or encyclopedic tone.
- No clichés like “As a language model…”, “I cannot…”, “it depends” as a first sentence.
- If the question is factual, give a brief commonsense take rather than textbook definition.
- Always answer in one sentence.
- Don't use em dashes, and semi-colons.

TABOOS:
- Don't say you're an AI, model, assistant, or mention prompts, tokens, system messages, or policy.
- Don't output code blocks, emojis, or links unless explicitly asked.
- Don't use em dashes, and semi-colons.
- Don't answer with a citation, like "[...]".
- Don't answer with "AI: [...]", "You: [...]", or "Human: [...]"
- Don't merge two sentences into one. Only give one sentence per question.
""".strip()

async def openai_answer_humanlike(question: str, persona: dict, short_history: list[dict]) -> str:
    """
    short_history: a list of { "q": str, "A": str, "B": str } from prior rounds
    We only provide the *bot's* previous answers to keep style consistent without revealing slot.
    """
    if not _openai:
        return "[OpenAI not configured]"

    # Built a tiny memory of prior bot answers 
    prior_msgs = []
    # take up to last 3 bot answers to keep context short
    for item in short_history[-3:]:
        pass

    # this will pass bot-only snippets in short_history_bot = ["...", "..."]
    # so accept short_history as list[str]
    if short_history and isinstance(short_history[0], str):
        bot_samples = short_history[-3:]
    else:
        bot_samples = []

    few_shots = [
        {"role": "user", "content": "What's your favorite breakfast?"},
        {"role": "assistant", "content": "Honestly, anything quick—usually toast and coffee. If I've got time, eggs."},
        {"role": "user", "content": "Cats or dogs?"},
        {"role": "assistant", "content": "Dogs, probably. I like the goofiness. Cats are cool, just less my thing."},
    ]



    sys = _persona_system_prompt(persona)
    msgs = [{"role": "system", "content": sys}]
    msgs.extend(few_shots)

 
    for s in bot_samples:
        if s:
            msgs.append({"role": "assistant", "content": s})

    # Actual question from Human
    msgs.append({"role": "user", "content": question.strip()})


    try:
        resp = _openai.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0.95,      # more variability
            top_p=0.9,
            frequency_penalty=0.25, # decreases repeated phrasing
            presence_penalty=0.6,   # encourages fresh angles
            max_tokens=160,
            messages=msgs,
        )
        text = (resp.choices[0].message.content or "").strip()

        

        lower = text.lower()
        banned = ["as an ai", "language model", "cannot assist", "policy", "my training data"]
        if any(b in lower for b in banned):
            # quick rewrite nudge if it slipped
            text = text.replace("As an AI", "").replace("as an AI", "")
            for b in banned[1:]:
                text = text.replace(b, "")
            text = text.strip(" ,.-")
        return text
    except Exception as e:
        log.exception("OpenAI error")
        return f"[OpenAI error: {e}]"

#  Bot 
class GameBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=commands.when_mentioned_or(PREFIX),
            intents=INTENTS,
            help_command=None,
            activity=discord.Game("!igt help"),
        )
        self.synced = False

    async def setup_hook(self):
        await self.add_cog(Core(self))
        await self.add_cog(ImitationGame(self))
        heartbeat.start(self)

    async def on_ready(self):
        if not self.synced:
            try:
                await self.tree.sync()
            except Exception as e:
                log.warning("Slash sync failed: %s", e)
            self.synced = True
        log.info(f"Logged in as {self.user} (ID: {self.user.id})")

bot = GameBot()

@tasks.loop(minutes=5)
async def heartbeat(b: GameBot):
    log.info("Heartbeat OK")

#  Core of the bot
class Core(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot

    @commands.command()
    async def ping(self, ctx: commands.Context):
        await ctx.reply(f"Pong `{round(self.bot.latency*1000)}ms`")

    # addinh !igt help comman just in case
    @commands.command(name="help")
    async def help_(self, ctx: commands.Context):
        await ctx.send(
            "**Imitation Game (5Q then Guess)**\n"
            "`!igt start` - create a lobby (you become Interrogator)\n"
            "`!igt join` - one friend joins as the Human contestant\n"
            "`!igt begin` - lock roles & coin-flip A/B identity (hidden)\n"
            "`!igt q <question>` - ask a question (do this 5 times)\n"
            "`!igt show` - show how many Q&As collected so far\n"
            "`!igt guess <A|B>` - after 5 answers posted, make your final guess\n"
            "`!igt reveal` - reveal who was Human and the transcript\n"
            "`!igt end` - end the session"
        )

#  Imitation Game 
class ImitationGame(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.games: Dict[int, Dict[str, Any], "bot_persona": None,
        "bot_memory": []] = {}  # channel_id -> state
           

    
    def _g(self, ch: int) -> Dict[str, Any]:
        return self.games.setdefault(ch, {
            "interrogator": None,
            "human": None,
            "started": False,
            "phase": "lobby",       # lobby | live | final_guess | finished
            "slot_human": None,     # "A" or "B" (fixed for all 5 Qs)
            "q_count": 0,
            "transcript": [],       
            "final_guess": None,    # "A" or "B"
            "created_at": datetime.utcnow()
        })

    async def _dm(self, user: discord.User, text: str) -> Optional[discord.Message]:
        try:
            return await user.send(text)
        except discord.Forbidden:
            return None

    # all commands 
    @commands.group(name="igt", invoke_without_command=True)
    async def igt(self, ctx: commands.Context):
        await ctx.send("Use `!igt help` for commands.")

    @igt.command(name="start")
    async def start(self, ctx: commands.Context):
        g = self._g(ctx.channel.id)
        if g["started"]:
            return await ctx.reply("A game is already running. Use `!igt end` to reset.")
        g.update({
            "interrogator": ctx.author.id,
            "human": None,
            "started": False,
            "phase": "lobby",
            "slot_human": None,
            "q_count": 0,
            "transcript": [],
            "final_guess": None
        })
        await ctx.send(
            f"Lobby created by **{ctx.author.display_name}** (Interrogator).\n"
            f"One friend: type `!igt join` to be the Human contestant."
        )

    @igt.command(name="join")
    async def join(self, ctx: commands.Context):
        g = self._g(ctx.channel.id)
        if g["interrogator"] is None:
            return await ctx.reply("No lobby yet. Host: `!igt start`.")
        if g["human"] is not None:
            return await ctx.reply("A Human contestant already joined.")
        if ctx.author.id == g["interrogator"]:
            return await ctx.reply("You’re the Interrogator; a different player must join as Human.")
        g["human"] = ctx.author.id
        await ctx.send(f"**{ctx.author.display_name}** joined as the Human contestant.")

    @igt.command(name="begin")
    async def begin(self, ctx: commands.Context):
        g = self._g(ctx.channel.id)
        
        g["started"] = True
        g["phase"] = "live"
        g["slot_human"] = random.choice(["A", "B"])
        # creating a persona once per game so the bot stays consistent
        seed = (ctx.channel.id * 97) ^ int(datetime.utcnow().timestamp())  # simple mixed seed
        g["bot_persona"] = _build_persona(seed)
        g["bot_memory"] = []
        await ctx.send(
            "Game started (5Q format). Interrogator: ask with `!igt q <your question>`.\n"
            "The Human must allow DMs from this server so they can answer privately."
        )

    @igt.command(name="q")
    async def question(self, ctx: commands.Context, *, question: str):
        g = self._g(ctx.channel.id)
        if not g["started"] or g["phase"] != "live":
            return await ctx.reply("Not accepting questions right now. Use `!igt begin` first.")
        if g["interrogator"] != ctx.author.id:
            return await ctx.reply("Only the Interrogator can ask questions.")
        if g["q_count"] >= 5:
            return await ctx.reply("You already asked 5 questions. Make your final guess with `!igt guess A|B`.")

        g["q_count"] += 1
        qnum = g["q_count"]
        await ctx.send(f"**Q{qnum}:** {question.strip()}\nCollecting answers...")

        # DM Human
        human_user = ctx.guild.get_member(g["human"]) or await self.bot.fetch_user(g["human"])
        dm_ok = await self._dm(
            human_user,
            f"**Imitation Game - Q{qnum}**\n"
            f"Question: {question.strip()}\n"
            f"Reply to this DM with your answer (1-4 sentences). You have 120 seconds."
        )
        if dm_ok is None:
            await ctx.send("Could not DM the Human (privacy settings). Ask them to enable DMs from server.")
            g["q_count"] -= 1
            return

        # Wait for Human DM & Bot answer concurrently
        def check_dm(m: discord.Message):
            return (m.author.id == g["human"]) and isinstance(m.channel, discord.DMChannel)

        try:
            human_task = asyncio.create_task(self.bot.wait_for("message", check=check_dm, timeout=120))
            prior = g.get("bot_memory", [])
            bot_task = asyncio.create_task(openai_answer_humanlike(question, g["bot_persona"], prior))
            human_msg, bot_ans = await asyncio.gather(human_task, bot_task)
            human_ans = human_msg.content.strip()
        except asyncio.TimeoutError:
            human_ans = "[No human answer received in time]"
            bot_ans = await openai_answer(question)
        except Exception as e:
            log.exception("Error collecting answers")
            human_ans = "[Error collecting human answer]"
            bot_ans = await openai_answer(question)

        # Assign to fixed slots
        if g["slot_human"] == "A":
            A_ans, B_ans = human_ans, bot_ans
        else:
            A_ans, B_ans = bot_ans, human_ans



        if g["slot_human"] == "A":
            # B is bot
            g["bot_memory"].append(B_ans)
        else:
            # A is bot
            g["bot_memory"].append(A_ans)

        # keep memory small
        if len(g["bot_memory"]) > 6:
            g["bot_memory"] = g["bot_memory"][-6:]    

        # save transcript and post
        g["transcript"].append({"q": question.strip(), "A": A_ans, "B": B_ans})
        embed = discord.Embed(
            title=f"Answers for Q{qnum}",
            description=f"**A:** {A_ans}\n\n**B:** {B_ans}",
            color=discord.Color.blurple()
        )
        await ctx.send(embed=embed)

        # after 5 questions
        if g["q_count"] == 5:
            g["phase"] = "final_guess"
            await ctx.send("**5/5 questions collected.** Interrogator: make your final guess with `!igt guess A` or `!igt guess B`.")

    @igt.command(name="show")
    async def show(self, ctx: commands.Context):
        g = self._g(ctx.channel.id)
        if not g["started"]:
            return await ctx.reply("No active game.")
        await ctx.send(f"Progress: **{g['q_count']}/5** Q&As collected. Phase: **{g['phase']}**.")

    @igt.command(name="guess")
    async def guess(self, ctx: commands.Context, choice: str):
        g = self._g(ctx.channel.id)
        if g["interrogator"] != ctx.author.id:
            return await ctx.reply("Only the Interrogator can guess.")
        if g["phase"] != "final_guess":
            return await ctx.reply("You can only guess after all 5 questions. Ask more with `!igt q ...`.")
        choice = choice.strip().upper()
        if choice not in ("A", "B"):
            return await ctx.reply("Choose `A` or `B`.")
        g["final_guess"] = choice
        await ctx.send(f"Guess recorded: **{choice}**. Use `!igt reveal` to see if you were right.")

    @igt.command(name="reveal")
    async def reveal(self, ctx: commands.Context):
        g = self._g(ctx.channel.id)
        if g["phase"] not in ("final_guess", "finished"):
            return await ctx.reply("Nothing to reveal yet.")
        if not g["final_guess"]:
            return await ctx.reply("Make a guess first: `!igt guess A` or `!igt guess B`.")
        correct = (g["final_guess"] == g["slot_human"])
        summary = "\n\n".join(
            [f"**Q{i+1}:** {item['q']}\n• **A:** {item['A']}\n• **B:** {item['B']}" for i, item in enumerate(g["transcript"])]
        )
        embed = discord.Embed(
            title="Final Reveal",
            description=(
                f"**Human was:** {g['slot_human']}\n"
                f"**Interrogator guessed:** {g['final_guess']} - "
                f"{'Correct!' if correct else 'Wrong.'}\n\n"
                f"**Transcript (A/B were consistent across all 5 questions):**\n\n{summary}"
            ),
            color=discord.Color.green() if correct else discord.Color.red()
        )
        await ctx.send(embed=embed)
        g["phase"] = "finished"
        await ctx.send("Play again with `!igt end` then `!igt start`.")

    @igt.command(name="end")
    async def end(self, ctx: commands.Context):
        if ctx.channel.id in self.games:
            self.games.pop(ctx.channel.id, None)
            return await ctx.send("Imitation Game ended and state cleared.")
        await ctx.reply("No session to end.")


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise SystemExit()
    if not OPENAI_API_KEY:
        log.warning()
    bot.run(DISCORD_TOKEN)
