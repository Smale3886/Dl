import os
import subprocess
import asyncio
import re
import json
from datetime import datetime, timedelta
from pyrogram import Client, filters
from pyrogram.types import Message

# Bot configuration
API_ID = ''
API_HASH = ''
BOT_TOKEN = ''

app = Client("n_m3u8dl_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

# JSON file for storing saved commands
SAVE_FILE = "save.json"

# Load saved data
def load_saved_data():
    if os.path.exists(SAVE_FILE):
        with open(SAVE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

# Save data to JSON
def save_data(data):
    with open(SAVE_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

# Extract metadata from video file using ffprobe
async def get_video_metadata(video_path):
    cmd = [
        'ffprobe', '-v', 'error',
        '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height,codec_name',
        '-of', 'json',
        video_path
    ]
    
    process = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )
    stdout, _ = await process.communicate()
    
    try:
        data = json.loads(stdout.decode())
        video_codec = data['streams'][0].get('codec_name', 'UNKNOWN')
        width = data['streams'][0].get('width', 0)
        height = data['streams'][0].get('height', 0)
        quality = f"{height}p" if height else "UNKNOWNp"
        return video_codec.upper(), quality
    except:
        return "UNKNOWN", "UNKNOWNp"

# Get audio tracks information
async def get_audio_metadata(video_path):
    cmd = [
        'ffprobe', '-v', 'error',
        '-select_streams', 'a',
        '-show_entries', 'stream=codec_name:stream_tags=language',
        '-of', 'json',
        video_path
    ]
    
    process = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )
    stdout, _ = await process.communicate()
    
    try:
        data = json.loads(stdout.decode())
        audio_langs = []
        audio_codec = "UNKNOWN"
        
        for stream in data.get('streams', []):
            lang = stream.get('tags', {}).get('language', 'UND')
            audio_langs.append(lang.upper())
            if not audio_codec or audio_codec == "UNKNOWN":
                audio_codec = stream.get('codec_name', 'UNKNOWN').upper()
        
        lang_str = "+".join(audio_langs) if audio_langs else "UND"
        return audio_codec, lang_str
    except:
        return "UNKNOWN", "UND"

# Apply FFmpeg aspect ratio conversion
async def apply_aspect_ratio(input_file, output_file, ratio, status_msg):
    await status_msg.edit_text(f"**Converting aspect ratio to {ratio}...**")
    
    # Parse ratio (e.g., "4:3" -> "4/3")
    ratio_ffmpeg = ratio.replace(":", "/")
    
    cmd = [
        'ffmpeg', '-i', input_file,
        '-vf', f'setdar={ratio_ffmpeg}',
        '-c:v', 'libx264', '-crf', '18',
        '-c:a', 'copy',
        '-y', output_file
    ]
    
    process = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )
    
    await process.communicate()
    
    if process.returncode == 0 and os.path.exists(output_file):
        return True
    return False

# Progress callback for upload
async def progress_callback(current, total, message: Message, filename: str):
    percentage = (current / total) * 100
    await message.edit_text(
        f"**Uploading:** `{filename}`\n"
        f"**Progress:** {percentage:.1f}%\n"
        f"**Uploaded:** {current / (1024**2):.2f} MB / {total / (1024**2):.2f} MB"
    )

# /s command - Save N_m3u8DL-RE command
@app.on_message(filters.command("s") & filters.private)
async def save_command(client: Client, message: Message):
    try:
        # Parse command: /s "command" -n "name" -offset "offset"
        text = message.text.split(maxsplit=1)
        if len(text) < 2:
            await message.reply_text(
                "**Usage:**\n"
                "`/s \"N_m3u8DL-RE command\" -n \"save_name\" -offset \"offset_value\"`\n\n"
                "**Example:**\n"
                "`/s \"N_m3u8DL-RE.exe mpd_url --key kid:keys --use-shaka-packager\" -n \"TAM\" -offset \"-2000\"`"
            )
            return
        
        content = text[1]
        
        # Extract command (between first quotes)
        command_match = re.search(r'"([^"]+)"', content)
        if not command_match:
            await message.reply_text("**Error:** Command not found. Wrap command in quotes.")
            return
        
        command = command_match.group(1)
        
        # Extract -n parameter
        name_match = re.search(r'-n\s+"([^"]+)"', content)
        if not name_match:
            await message.reply_text("**Error:** Missing -n parameter for save name.")
            return
        
        save_name = name_match.group(1)
        
        # Extract -offset parameter
        offset_match = re.search(r'-offset\s+"([^"]+)"', content)
        offset = offset_match.group(1) if offset_match else "0"
        
        # Load existing data
        saved_data = load_saved_data()
        
        # Save to JSON
        saved_data[save_name] = {
            "command": command,
            "offset": offset,
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
        save_data(saved_data)
        
        await message.reply_text(
            f"**Saved successfully!**\n\n"
            f"**Name:** `{save_name}`\n"
            f"**Offset:** `{offset}`\n"
            f"**Command:** `{command[:100]}...`\n\n"
            f"Use `/dl \"{save_name}\" 00:00:10 test` to download and upload."
        )
    
    except Exception as e:
        await message.reply_text(f"**Error:** `{str(e)}`")

# /dl command - Download and upload with metadata
@app.on_message(filters.command("dl") & filters.private)
async def download_command(client: Client, message: Message):
    try:
        # Parse: /dl "save_name" duration output_name [-r ratio]
        text = message.text.split(maxsplit=1)
        if len(text) < 2:
            await message.reply_text(
                "**Usage:**\n"
                "`/dl \"save_name\" duration output_name [-r ratio]`\n\n"
                "**Example:**\n"
                "`/dl \"TAM\" 00:00:10 test -r 4:3`"
            )
            return
        
        content = text[1]
        
        # Extract save_name (between quotes)
        name_match = re.search(r'"([^"]+)"', content)
        if not name_match:
            await message.reply_text("**Error:** Save name not found. Wrap in quotes.")
            return
        
        save_name = name_match.group(1)
        
        # Load saved data
        saved_data = load_saved_data()
        
        if save_name not in saved_data:
            await message.reply_text(
                f"**Error:** `{save_name}` not found in saved data.\n"
                f"Use `/list` to see saved commands."
            )
            return
        
        saved_info = saved_data[save_name]
        command = saved_info["command"]
        offset = saved_info["offset"]
        
        # Extract duration and output name
        parts = content.split()
        duration = parts[1] if len(parts) > 1 else "00:00:10"
        output_name = parts[2] if len(parts) > 2 else "output"
        
        # Extract aspect ratio if provided
        ratio_match = re.search(r'-r\s+(\d+:\d+)', content)
        aspect_ratio = ratio_match.group(1) if ratio_match else None
        
        status_msg = await message.reply_text("**Processing...**\nStarting download...")
        
        # Build N_m3u8DL-RE command with offset
        if command.startswith("N_m3u8DL-RE.exe"):
            command = command.replace("N_m3u8DL-RE.exe", "", 1).strip()
        
        # Update duration in command
        command = re.sub(r'--live-record-limit\s+\S+', f'--live-record-limit {duration}', command)
        
        # Update save-name in command
        temp_save_name = f"temp_{save_name}"
        command = re.sub(r'--save-name\s+\S+', f'--save-name {temp_save_name}', command)
        
        # Add offset parameter
        exe_path = "N_m3u8DL-RE.exe"
        full_cmd = f'{exe_path} {command}'
        
        await status_msg.edit_text(
            f"**Downloading...**\n"
            f"**Name:** `{save_name}`\n"
            f"**Duration:** `{duration}`\n"
            f"**Offset:** `{offset}ms`"
        )
        
        # Execute N_m3u8DL-RE
        process = await asyncio.create_subprocess_shell(
            full_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        
        stdout, stderr = await process.communicate()
        
        if process.returncode != 0:
            error_msg = stderr.decode('utf-8', errors='ignore')
            await status_msg.edit_text(
                f"**Download Error:**\n`{error_msg[:500]}`"
            )
            return
        
        # Find downloaded file
        temp_file = f"{temp_save_name}.mkv"
        if not os.path.exists(temp_file):
            await status_msg.edit_text(
                f"**Error:** Output file `{temp_file}` not found!"
            )
            return
        
        # Get current date and time info
        now = datetime.now()
        current_date = now.strftime("%Y-%m-%d")
        
        # Calculate recording time based on offset
        offset_ms = int(offset) if offset else 0
        offset_seconds = abs(offset_ms) / 1000
        
        if offset_ms < 0:
            # Negative offset means recording starts before current time
            rec_start = now - timedelta(seconds=offset_seconds)
        else:
            rec_start = now + timedelta(seconds=offset_seconds)
        
        # Parse duration to get end time
        duration_parts = duration.split(":")
        duration_seconds = int(duration_parts[0]) * 3600 + int(duration_parts[1]) * 60 + int(duration_parts[2])
        rec_end = rec_start + timedelta(seconds=duration_seconds)
        
        time_range = f"{rec_start.strftime('%H.%M')}-{rec_end.strftime('%H.%M')}"
        
        # Get video metadata
        await status_msg.edit_text("**Extracting metadata...**")
        video_codec, quality = await get_video_metadata(temp_file)
        audio_codec, audio_langs = await get_audio_metadata(temp_file)
        
        # Build final filename
        final_filename = (
            f"{save_name}.-n {output_name}.[{current_date}].[{time_range}]."
            f"{quality}.JT.WEB-DL.{audio_langs}.{audio_codec}.{video_codec}-metadata.mkv"
        )
        
        # Apply aspect ratio if specified
        if aspect_ratio:
            converted_file = f"converted_{temp_save_name}.mkv"
            success = await apply_aspect_ratio(temp_file, converted_file, aspect_ratio, status_msg)
            
            if success:
                os.remove(temp_file)
                temp_file = converted_file
            else:
                await status_msg.edit_text("**Warning:** Aspect ratio conversion failed. Using original file.")
        
        # Rename to final filename
        os.rename(temp_file, final_filename)
        
        # Get file size
        file_size = os.path.getsize(final_filename)
        file_size_mb = file_size / (1024 ** 2)
        
        # Build caption
        caption = (
            f"**{save_name}**\n\n"
            f"📅 Date: {current_date}\n"
            f"🕐 Time: {time_range}\n"
            f"📺 Quality: {quality}\n"
            f"🎬 Video: {video_codec}\n"
            f"🔊 Audio: {audio_codec} ({audio_langs})\n"
            f"📦 Size: {file_size_mb:.2f} MB\n"
            f"⏱️ Offset: {offset}ms"
        )
        
        if aspect_ratio:
            caption += f"\n📐 Ratio: {aspect_ratio}"
        
        await status_msg.edit_text(
            f"**Upload starting...**\n"
            f"File: `{final_filename[:50]}...`"
        )
        
        # Upload to Telegram
        await client.send_video(
            chat_id=message.chat.id,
            video=final_filename,
            caption=caption,
            supports_streaming=True,
            progress=progress_callback,
            progress_args=(status_msg, final_filename)
        )
        
        await status_msg.delete()
        
        # Cleanup
        try:
            os.remove(final_filename)
        except:
            pass
    
    except Exception as e:
        await message.reply_text(f"**Error:** `{str(e)}`")

# /list command - Show saved commands
@app.on_message(filters.command("list") & filters.private)
async def list_commands(client: Client, message: Message):
    saved_data = load_saved_data()
    
    if not saved_data:
        await message.reply_text("**No saved commands found.**")
        return
    
    text = "**Saved Commands:**\n\n"
    for name, info in saved_data.items():
        text += (
            f"**Name:** `{name}`\n"
            f"**Offset:** `{info['offset']}`\n"
            f"**Saved:** {info['saved_at']}\n"
            f"**Command:** `{info['command'][:80]}...`\n\n"
        )
    
    await message.reply_text(text)

# /delete command - Delete saved command
@app.on_message(filters.command("delete") & filters.private)
async def delete_command(client: Client, message: Message):
    try:
        text = message.text.split(maxsplit=1)
        if len(text) < 2:
            await message.reply_text("**Usage:** `/delete save_name`")
            return
        
        save_name = text[1].strip()
        saved_data = load_saved_data()
        
        if save_name in saved_data:
            del saved_data[save_name]
            save_data(saved_data)
            await message.reply_text(f"**Deleted:** `{save_name}`")
        else:
            await message.reply_text(f"**Error:** `{save_name}` not found.")
    
    except Exception as e:
        await message.reply_text(f"**Error:** `{str(e)}`")

# /start command
@app.on_message(filters.command("start") & filters.private)
async def start_handler(client: Client, message: Message):
    await message.reply_text(
        "**Welcome to N_m3u8DL-RE Bot!**\n\n"
        "**Commands:**\n"
        "• `/s \"command\" -n \"name\" -offset \"offset\"` - Save command\n"
        "• `/dl \"name\" duration output [-r ratio]` - Download & upload\n"
        "• `/list` - Show saved commands\n"
        "• `/delete name` - Delete saved command\n\n"
        "**Example:**\n"
        "`/s \"N_m3u8DL-RE.exe url --key kid:keys --use-shaka-packager\" -n \"TAM\" -offset \"-2000\"`\n"
        "`/dl \"TAM\" 00:00:10 test -r 4:3`"
    )

print("Bot is starting...")
app.run()
