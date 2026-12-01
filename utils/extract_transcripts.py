#!/usr/bin/env python3
"""
Extract transcripts from call log files and create transcript files.

This script processes existing call log JSON files and extracts transcript
events to create readable transcript files.
"""

import json
import sys
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional

# Add project root to path
_PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from utils.config import get_calls_logs_dir, get_transcript_logs_dir


def extract_transcript_events(log_file: Path) -> List[Dict[str, Any]]:
    """
    Extract transcript events from a call log file.
    
    Args:
        log_file: Path to call log JSON file
        
    Returns:
        List of transcript entries with timestamp, role, and text
    """
    transcript_entries = []
    
    try:
        with open(log_file, 'r', encoding='utf-8') as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError as e:
                    print(f"Warning: Skipping invalid JSON on line {line_num} of {log_file}: {e}")
                    continue
                
                # Check for transcript events from AI bot
                event_type = entry.get("event_type", "")
                data = entry.get("data", {})
                
                # Handle transcript/text/stt_result events from AI
                if event_type in ["ai_message_received"]:
                    message_data = data.get("message", {})
                    ai_event_type = message_data.get("event_type", "")
                    
                    if ai_event_type in ["transcript", "text", "stt_result"]:
                        transcript = (
                            message_data.get("text") or 
                            message_data.get("transcript") or 
                            message_data.get("result") or
                            ""
                        )
                        if transcript and transcript.strip():
                            timestamp = entry.get("timestamp", "")
                            # Parse ISO timestamp to readable format
                            try:
                                if timestamp.endswith("Z"):
                                    dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                                else:
                                    dt = datetime.fromisoformat(timestamp)
                                readable_time = dt.strftime("%Y-%m-%d %H:%M:%S")
                            except:
                                readable_time = timestamp
                            
                            transcript_entries.append({
                                "timestamp": readable_time,
                                "role": "user",
                                "text": transcript.strip()
                            })
                
                # Also check for direct transcript events in payload
                if "direction" in entry:
                    payload = entry.get("payload", {})
                    if isinstance(payload, dict):
                        event = payload.get("event", "")
                        if event in ["transcript", "text", "stt_result"]:
                            transcript = (
                                payload.get("text") or 
                                payload.get("transcript") or 
                                payload.get("result") or
                                ""
                            )
                            if transcript and transcript.strip():
                                timestamp = entry.get("timestamp", "")
                                try:
                                    if timestamp.endswith("Z"):
                                        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                                    else:
                                        dt = datetime.fromisoformat(timestamp)
                                    readable_time = dt.strftime("%Y-%m-%d %H:%M:%S")
                                except:
                                    readable_time = timestamp
                                
                                transcript_entries.append({
                                    "timestamp": readable_time,
                                    "role": "user",
                                    "text": transcript.strip()
                                })
    
    except Exception as e:
        print(f"Error reading log file {log_file}: {e}")
        return []
    
    return transcript_entries


def create_transcript_file(
    log_file: Path,
    transcript_entries: List[Dict[str, Any]],
    output_dir: Path
) -> Optional[Path]:
    """
    Create a transcript file from extracted entries.
    
    Args:
        log_file: Original call log file path
        transcript_entries: List of transcript entries
        output_dir: Directory to save transcript file
        
    Returns:
        Path to created transcript file, or None if failed
    """
    if not transcript_entries:
        return None
    
    # Extract call SID from log file name
    # Format: {call_sid}_{timestamp}.json
    log_stem = log_file.stem
    parts = log_stem.split("_")
    call_sid = parts[0] if parts else "unknown"
    
    # Create date directory
    date_str = datetime.now().strftime("%Y-%m-%d")
    date_dir = output_dir / date_str
    date_dir.mkdir(parents=True, exist_ok=True)
    
    # Create transcript file
    transcript_file = date_dir / f"{call_sid}.txt"
    
    try:
        with open(transcript_file, 'w', encoding='utf-8') as f:
            # Write header
            f.write(f"Call Transcript\n")
            f.write(f"Call SID: {call_sid}\n")
            f.write(f"Source Log: {log_file.name}\n")
            f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write("=" * 80 + "\n\n")
            
            # Write transcript entries
            for entry in transcript_entries:
                role_label = "Customer" if entry["role"] == "user" else "Bot"
                f.write(f"[{entry['timestamp']}] {role_label}:\n")
                f.write(f"{entry['text']}\n\n")
            
            # Write footer
            f.write("=" * 80 + "\n")
            f.write(f"Total entries: {len(transcript_entries)}\n")
        
        return transcript_file
    except Exception as e:
        print(f"Error creating transcript file {transcript_file}: {e}")
        return None


def process_call_log(log_file: Path, output_dir: Path) -> bool:
    """
    Process a single call log file and create transcript.
    
    Args:
        log_file: Path to call log file
        output_dir: Directory to save transcript file
        
    Returns:
        True if successful, False otherwise
    """
    print(f"Processing: {log_file}")
    
    transcript_entries = extract_transcript_events(log_file)
    
    if not transcript_entries:
        print(f"  No transcript events found in {log_file.name}")
        return False
    
    transcript_file = create_transcript_file(log_file, transcript_entries, output_dir)
    
    if transcript_file:
        print(f"  Created transcript: {transcript_file} ({len(transcript_entries)} entries)")
        return True
    else:
        print(f"  Failed to create transcript for {log_file.name}")
        return False


def process_all_logs(calls_dir: Path, output_dir: Path, date_filter: Optional[str] = None):
    """
    Process all call log files in the calls directory.
    
    Args:
        calls_dir: Directory containing call log files
        output_dir: Directory to save transcript files
        date_filter: Optional date filter (YYYY-MM-DD) to process only specific date
    """
    if not calls_dir.exists():
        print(f"Error: Calls directory does not exist: {calls_dir}")
        return
    
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Find all JSON log files
    log_files = []
    
    if date_filter:
        # Process specific date directory
        date_dir = calls_dir / date_filter
        if date_dir.exists() and date_dir.is_dir():
            log_files.extend(date_dir.glob("*.json"))
    else:
        # Process all date directories
        for date_dir in calls_dir.iterdir():
            if date_dir.is_dir():
                log_files.extend(date_dir.glob("*.json"))
    
    if not log_files:
        print(f"No log files found in {calls_dir}")
        return
    
    print(f"Found {len(log_files)} log files to process")
    print(f"Output directory: {output_dir}\n")
    
    success_count = 0
    for log_file in sorted(log_files):
        if process_call_log(log_file, output_dir):
            success_count += 1
    
    print(f"\nCompleted: {success_count}/{len(log_files)} transcripts created")


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description="Extract transcripts from call log files")
    parser.add_argument(
        "--calls-dir",
        type=str,
        help="Directory containing call log files (default: from config)"
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        help="Directory to save transcript files (default: /var/www/html/livekit/logs/transcript)"
    )
    parser.add_argument(
        "--date",
        type=str,
        help="Process only specific date (YYYY-MM-DD format)"
    )
    parser.add_argument(
        "--file",
        type=str,
        help="Process single log file"
    )
    
    args = parser.parse_args()
    
    # Get directories
    calls_dir = Path(args.calls_dir) if args.calls_dir else Path(get_calls_logs_dir())
    output_dir = Path(args.output_dir) if args.output_dir else Path(get_transcript_logs_dir())
    
    if args.file:
        # Process single file
        log_file = Path(args.file)
        if not log_file.exists():
            print(f"Error: Log file does not exist: {log_file}")
            sys.exit(1)
        process_call_log(log_file, output_dir)
    else:
        # Process all logs
        process_all_logs(calls_dir, output_dir, args.date)


if __name__ == "__main__":
    main()
