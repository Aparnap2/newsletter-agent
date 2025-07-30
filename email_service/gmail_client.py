import os
import base64
import json
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Optional
from datetime import datetime

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from utils.logger import setup_logger
from config import config

logger = setup_logger(__name__)

class GmailClient:
    SCOPES = ['https://www.googleapis.com/auth/gmail.send']
    
    def __init__(self):
        self.credentials_path = config.GMAIL_CREDENTIALS_PATH
        self.token_path = config.GMAIL_TOKEN_PATH
        self.sender_email = config.SENDER_EMAIL
        self.service = None
        self._authenticate()
    
    def _authenticate(self):
        """Authenticate with Gmail API"""
        creds = None
        
        # Load existing token
        if os.path.exists(self.token_path):
            try:
                creds = Credentials.from_authorized_user_file(self.token_path, self.SCOPES)
            except Exception as e:
                logger.error(f"Error loading existing token: {str(e)}")
        
        # If there are no (valid) credentials available, let the user log in
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception as e:
                    logger.error(f"Error refreshing token: {str(e)}")
                    creds = None
            
            if not creds:
                if not os.path.exists(self.credentials_path):
                    raise FileNotFoundError(
                        f"Gmail credentials file not found at {self.credentials_path}. "
                        "Please download it from Google Cloud Console."
                    )
                
                flow = InstalledAppFlow.from_client_secrets_file(
                    self.credentials_path, self.SCOPES
                )
                creds = flow.run_local_server(port=0)
            
            # Save the credentials for the next run
            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())
        
        try:
            self.service = build('gmail', 'v1', credentials=creds)
            logger.info("Gmail API authentication successful")
        except Exception as e:
            logger.error(f"Error building Gmail service: {str(e)}")
            raise
    
    def create_message(
        self, 
        to_emails: List[str], 
        subject: str, 
        body_html: str,
        body_text: Optional[str] = None
    ) -> dict:
        """Create a message for an email"""
        
        message = MIMEMultipart('alternative')
        message['to'] = ', '.join(to_emails)
        message['from'] = self.sender_email
        message['subject'] = subject
        
        # Add text version if provided
        if body_text:
            text_part = MIMEText(body_text, 'plain')
            message.attach(text_part)
        
        # Add HTML version
        html_part = MIMEText(body_html, 'html')
        message.attach(html_part)
        
        # Encode the message
        raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
        
        return {'raw': raw_message}
    
    def send_email(
        self, 
        to_emails: List[str], 
        subject: str, 
        body_html: str,
        body_text: Optional[str] = None
    ) -> bool:
        """Send an email using Gmail API"""
        
        if not self.service:
            logger.error("Gmail service not initialized")
            return False
        
        try:
            message = self.create_message(to_emails, subject, body_html, body_text)
            
            result = self.service.users().messages().send(
                userId="me", 
                body=message
            ).execute()
            
            logger.info(f"Email sent successfully. Message ID: {result['id']}")
            logger.info(f"Recipients: {', '.join(to_emails)}")
            return True
            
        except HttpError as error:
            logger.error(f"Gmail API error: {error}")
            return False
        except Exception as e:
            logger.error(f"Error sending email: {str(e)}")
            return False
    
    def format_newsletter_html(self, newsletter_content: str, subject: str) -> str:
        """Format newsletter content as HTML email"""
        
        # Convert markdown-style formatting to HTML
        html_content = newsletter_content.replace('\n', '<br>')
        
        # Replace markdown headers with HTML headers
        import re
        html_content = re.sub(r'\*\*(.*?)\*\*', r'<strong>\1</strong>', html_content)
        html_content = re.sub(r'# (.*?)<br>', r'<h1>\1</h1>', html_content)
        html_content = re.sub(r'## (.*?)<br>', r'<h2>\1</h2>', html_content)
        html_content = re.sub(r'### (.*?)<br>', r'<h3>\1</h3>', html_content)
        
        # Create full HTML template
        html_template = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>{subject}</title>
            <style>
                body {{
                    font-family: Arial, sans-serif;
                    line-height: 1.6;
                    color: #333;
                    max-width: 600px;
                    margin: 0 auto;
                    padding: 20px;
                }}
                h1 {{
                    color: #2c3e50;
                    border-bottom: 2px solid #3498db;
                    padding-bottom: 10px;
                }}
                h2 {{
                    color: #34495e;
                    margin-top: 30px;
                }}
                h3 {{
                    color: #7f8c8d;
                }}
                .header {{
                    background-color: #f8f9fa;
                    padding: 20px;
                    border-radius: 5px;
                    margin-bottom: 20px;
                }}
                .footer {{
                    margin-top: 40px;
                    padding-top: 20px;
                    border-top: 1px solid #eee;
                    font-size: 12px;
                    color: #666;
                }}
                a {{
                    color: #3498db;
                    text-decoration: none;
                }}
                a:hover {{
                    text-decoration: underline;
                }}
            </style>
        </head>
        <body>
            <div class="header">
                <h1>{config.NEWSLETTER_TITLE}</h1>
                <p><strong>Date:</strong> {datetime.now().strftime('%B %d, %Y')}</p>
            </div>
            
            <div class="content">
                {html_content}
            </div>
            
            <div class="footer">
                <p>This newsletter was generated by an AI agent. For questions or feedback, please reply to this email.</p>
                <p><em>Generated on {datetime.now().strftime('%Y-%m-%d at %H:%M:%S')}</em></p>
            </div>
        </body>
        </html>
        """
        
        return html_template
    
    def send_newsletter(self, newsletter_content: str, subject: str) -> bool:
        """Send the newsletter to all configured recipients"""
        
        if not config.RECIPIENT_EMAILS or not config.RECIPIENT_EMAILS[0]:
            logger.error("No recipient emails configured")
            return False
        
        # Format as HTML
        html_content = self.format_newsletter_html(newsletter_content, subject)
        
        # Create plain text version (simplified)
        text_content = newsletter_content.replace('**', '').replace('#', '')
        
        # Send email
        success = self.send_email(
            to_emails=config.RECIPIENT_EMAILS,
            subject=subject,
            body_html=html_content,
            body_text=text_content
        )
        
        if success:
            logger.info(f"Newsletter sent successfully to {len(config.RECIPIENT_EMAILS)} recipients")
        else:
            logger.error("Failed to send newsletter")
        
        return success