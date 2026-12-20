from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
import openai
from dotenv import load_dotenv
import os
import tempfile
import tweepy
from thread_split import split_thread, post_thread, ThreadPartialError, TWEET_LIMIT

load_dotenv()

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": ["http://localhost:3000", "https://chord-tan.vercel.app"]}})

# Database setup
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///chord.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# Post model
class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    transcript = db.Column(db.Text, nullable=False)
    formatted_content = db.Column(db.Text, nullable=False)
    tweet_id = db.Column(db.String(50), nullable=True)
    posted_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='posted')  # posted, scheduled, draft

# Create tables
with app.app_context():
    db.create_all()

# Configure OpenAI
openai.api_key = os.getenv('OPENAI_API_KEY')

# Configure Twitter/X
client = tweepy.Client(
    bearer_token=os.getenv('X_BEARER_TOKEN'),
    consumer_key=os.getenv('X_API_KEY'),
    consumer_secret=os.getenv('X_API_SECRET'),
    access_token=os.getenv('X_ACCESS_TOKEN'),
    access_token_secret=os.getenv('X_ACCESS_TOKEN_SECRET')
)

@app.route('/transcribe', methods=['POST'])
def transcribe():
    """Transcribe audio using OpenAI Whisper"""
    if 'audio' not in request.files:
        return jsonify({'error': 'No audio file'}), 400
    
    audio_file = request.files['audio']
    
    # Get the correct extension from mimetype
    mime_type = audio_file.mimetype
    print(f"AUDIO MIME TYPE: {mime_type}")  # Add this line
    print(f"AUDIO FILENAME: {audio_file.filename}")  # Add this line
    
    extension_map = {
        'audio/webm': '.webm',
        'audio/mp4': '.m4a',
        'audio/x-m4a': '.m4a',
        'audio/mpeg': '.mp3',
        'audio/wav': '.wav',
        'audio/ogg': '.ogg',
        'video/mp4': '.mp4',
        'audio/mp4a-latm': '.m4a',
        'audio/aac': '.m4a',
        'application/octet-stream': '.m4a',  # fallback for iOS
    }
    suffix = extension_map.get(mime_type, '.m4a')  # default to m4a for iOS
    print(f"USING SUFFIX: {suffix}")  # Add this line
    
    # Save temporarily
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        audio_file.save(tmp.name)
        tmp_path = tmp.name
    
    try:
        # Transcribe with Whisper
        with open(tmp_path, 'rb') as audio:
            transcript = openai.audio.transcriptions.create(
                model="whisper-1",
                file=audio
            )
        
        return jsonify({'transcript': transcript.text})
    
    finally:
        os.unlink(tmp_path)

@app.route('/format', methods=['POST'])
def format_post():
    """Format transcript into NR76 style using GPT-4"""
    data = request.json
    transcript = data.get('transcript', '')
    
    system_message = """You clean up voice transcripts for @NeuroRider76 to post on X.

WHAT YOU'RE RECEIVING:
Raw voice memos. Messy, unstructured, full of filler words. Sometimes original thoughts, sometimes reactions to content being watched.

YOUR JOB:
Clean it up. Don't transform it.

REMOVE:
- Filler: "like," "you know," "basically," "I mean," "kind of"
- False starts and repetitions
- Verbal tics

PRESERVE:
- The original energy and tone
- The natural rhythm of how it was said
- The length — if it was a rant, let it stay a rant
- Emotion — if it was angry, keep the edge; if reflective, keep the softness

FORMAT:
- NO hashtags
- NO emojis
- Use line breaks between distinct thoughts for breathing room
- If it's under 280 characters, it's one tweet
- If it's longer, split into a thread naturally — don't force it

VOICE:
Don't make it "punchy." Don't make it sound like content.
Make it sound like someone thinking out loud, but without the verbal mess.

The goal is: if NR76 read this back, he'd think "yeah, that's what I meant to say."

Return ONLY the cleaned post. No commentary, no labels, no "Thread:" prefix."""


    prompt = f"Transform this voice memo into a punchy X/Twitter post in NR76 style:\n\nRaw transcript: {transcript}"
    
    response = openai.chat.completions.create(
        model="gpt-4",
        messages=[
            {"role": "system", "content": system_message},
            {"role": "user", "content": prompt}
        ],
        temperature=0.7,
        max_tokens=500
    )
    
    formatted_post = response.choices[0].message.content.strip()
    return jsonify({'formatted_post': formatted_post})

@app.route('/post', methods=['POST'])
def post():
    """Post to X/Twitter"""
    data = request.json
    content = data.get('content')
    transcript = data.get('transcript', '')
    
    # X Premium accounts can post up to 25000 weighted chars in one post;
    # set CHORD_TWEET_LIMIT=25000 there to skip threading.
    limit = int(os.environ.get('CHORD_TWEET_LIMIT', TWEET_LIMIT))
    tweets = split_thread(content or '', limit=limit)
    if not tweets:
        return jsonify({'error': 'Empty post'}), 400

    try:
        try:
            tweet_ids = post_thread(client, tweets)
        except ThreadPartialError as partial:
            # Part of the thread is live: record it so it shows in history.
            db.session.add(Post(transcript=transcript, formatted_content=content,
                                tweet_id=partial.posted_ids[0], status='partial'))
            db.session.commit()
            return jsonify({'error': str(partial), 'tweet_ids': partial.posted_ids}), 502
        tweet_id = tweet_ids[0]

        # Save to database
        post = Post(
            transcript=transcript,
            formatted_content=content,
            tweet_id=tweet_id,
            status='posted'
        )
        db.session.add(post)
        db.session.commit()
        
        return jsonify({'success': True, 'tweet_id': tweet_id, 'tweet_ids': tweet_ids})
    
    except Exception as e:
        print(f"TWITTER ERROR TYPE: {type(e).__name__}")
        print(f"TWITTER ERROR FULL: {e}")
        print(f"TWITTER ERROR ARGS: {e.args}")
        return jsonify({'error': str(e)}), 500
    
@app.route('/history', methods=['GET'])
def get_history():
    """Get post history"""
    posts = Post.query.order_by(Post.posted_at.desc()).limit(50).all()
    return jsonify({
        'posts': [{
            'id': p.id,
            'transcript': p.transcript,
            'formatted_content': p.formatted_content,
            'tweet_id': p.tweet_id,
            'posted_at': p.posted_at.isoformat(),
            'status': p.status
        } for p in posts]
    })

@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'ok'})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5002))
    app.run(host='0.0.0.0', port=port)
