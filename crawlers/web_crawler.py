import asyncio
import aiohttp
from typing import List, Dict, Optional
from crawl4ai import AsyncWebCrawler
from crawl4ai.extraction_strategy import LLMExtractionStrategy
import feedparser
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
import requests

from utils.logger import setup_logger
from config import config

logger = setup_logger(__name__)

class WebCrawler:
    def __init__(self):
        self.timeout = config.CRAWL_TIMEOUT
        self.max_articles = config.MAX_ARTICLES_PER_TOPIC
        
    async def crawl_with_crawl4ai(self, url: str, topic: str) -> List[Dict]:
        """Crawl a single URL using Crawl4AI"""
        try:
            async with AsyncWebCrawler(verbose=True) as crawler:
                # Define extraction strategy for news articles
                extraction_strategy = LLMExtractionStrategy(
                    provider="openai",
                    api_token=config.OPENROUTER_API_KEY,
                    schema={
                        "type": "object",
                        "properties": {
                            "articles": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "title": {"type": "string"},
                                        "summary": {"type": "string"},
                                        "url": {"type": "string"},
                                        "published_date": {"type": "string"},
                                        "content": {"type": "string"}
                                    }
                                }
                            }
                        }
                    },
                    instruction=f"Extract news articles related to {topic}. Focus on recent articles with clear titles and summaries."
                )
                
                result = await crawler.arun(
                    url=url,
                    extraction_strategy=extraction_strategy,
                    bypass_cache=True
                )
                
                if result.success and result.extracted_content:
                    articles_data = result.extracted_content.get("articles", [])
                    return articles_data[:self.max_articles]
                else:
                    logger.warning(f"Failed to crawl {url}: {result.error_message}")
                    return []
                    
        except Exception as e:
            logger.error(f"Error crawling {url}: {str(e)}")
            return []
    
    def crawl_rss_feeds(self, rss_urls: List[str], topic: str) -> List[Dict]:
        """Crawl RSS feeds for articles"""
        articles = []
        
        for rss_url in rss_urls:
            try:
                feed = feedparser.parse(rss_url)
                
                for entry in feed.entries[:self.max_articles]:
                    article = {
                        "title": entry.get("title", ""),
                        "summary": entry.get("summary", ""),
                        "url": entry.get("link", ""),
                        "published_date": entry.get("published", ""),
                        "content": self._extract_content_from_url(entry.get("link", "")),
                        "topic": topic
                    }
                    articles.append(article)
                    
            except Exception as e:
                logger.error(f"Error parsing RSS feed {rss_url}: {str(e)}")
                
        return articles
    
    def _extract_content_from_url(self, url: str) -> str:
        """Extract content from a single URL using requests and BeautifulSoup"""
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            response = requests.get(url, headers=headers, timeout=self.timeout)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Remove script and style elements
            for script in soup(["script", "style"]):
                script.decompose()
            
            # Get text content
            text = soup.get_text()
            
            # Clean up text
            lines = (line.strip() for line in text.splitlines())
            chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
            text = ' '.join(chunk for chunk in chunks if chunk)
            
            # Return first 1000 characters
            return text[:1000] + "..." if len(text) > 1000 else text
            
        except Exception as e:
            logger.error(f"Error extracting content from {url}: {str(e)}")
            return ""
    
    async def fetch_live_data(self, topic: str) -> List[Dict]:
        """Main method to fetch live data for a topic"""
        logger.info(f"Fetching live data for topic: {topic}")
        
        all_articles = []
        
        # Crawl news sources using Crawl4AI
        crawl_tasks = []
        for source_url in config.NEWS_SOURCES:
            crawl_tasks.append(self.crawl_with_crawl4ai(source_url, topic))
        
        # Execute crawling tasks concurrently
        crawl_results = await asyncio.gather(*crawl_tasks, return_exceptions=True)
        
        for result in crawl_results:
            if isinstance(result, list):
                all_articles.extend(result)
            elif isinstance(result, Exception):
                logger.error(f"Crawling task failed: {str(result)}")
        
        # Filter articles by topic relevance and recency
        filtered_articles = self._filter_articles(all_articles, topic)
        
        logger.info(f"Found {len(filtered_articles)} relevant articles for {topic}")
        return filtered_articles
    
    def _filter_articles(self, articles: List[Dict], topic: str) -> List[Dict]:
        """Filter articles by relevance and recency"""
        filtered = []
        topic_keywords = topic.lower().split()
        
        for article in articles:
            # Check if article is relevant to topic
            title_lower = article.get("title", "").lower()
            summary_lower = article.get("summary", "").lower()
            
            relevance_score = 0
            for keyword in topic_keywords:
                if keyword in title_lower:
                    relevance_score += 2
                if keyword in summary_lower:
                    relevance_score += 1
            
            if relevance_score > 0:
                article["relevance_score"] = relevance_score
                article["topic"] = topic
                filtered.append(article)
        
        # Sort by relevance score and return top articles
        filtered.sort(key=lambda x: x.get("relevance_score", 0), reverse=True)
        return filtered[:self.max_articles]