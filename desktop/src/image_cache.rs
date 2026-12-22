//! 远程演出海报异步拉取、解码与内存缓存（支持 PNG / JPEG / WebP）。

use std::collections::{HashMap, HashSet, VecDeque};
use std::io::Read;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use cpui::{Bitmap, Waker};
use ureq::Agent;

const MAX_CACHED_IMAGES: usize = 160;
const MAX_IMAGE_BYTES: usize = 12 * 1024 * 1024;

#[derive(Clone)]
pub enum ImageEntry {
    Loading,
    Ready(Bitmap),
    Failed,
}

struct CacheInner {
    entries: HashMap<String, ImageEntry>,
    order: VecDeque<String>,
    inflight: HashSet<String>,
}

#[derive(Clone)]
pub struct ImageCache {
    inner: Arc<Mutex<CacheInner>>,
    agent: Agent,
}

impl ImageCache {
    pub fn new() -> Self {
        let config = Agent::config_builder()
            .http_status_as_error(true)
            .timeout_connect(Some(Duration::from_secs(6)))
            .timeout_global(Some(Duration::from_secs(15)))
            .build();
        Self {
            inner: Arc::new(Mutex::new(CacheInner {
                entries: HashMap::new(),
                order: VecDeque::new(),
                inflight: HashSet::new(),
            })),
            agent: config.into(),
        }
    }

    pub fn get_or_fetch(&self, url: &str, waker: &Waker) -> ImageEntry {
        let key = url.trim();
        if key.is_empty() {
            return ImageEntry::Failed;
        }
        let should_spawn = {
            let mut guard = self.inner.lock().unwrap();
            if let Some(entry) = guard.entries.get(key) {
                return entry.clone();
            }
            if guard.inflight.insert(key.to_string()) {
                guard.entries.insert(key.to_string(), ImageEntry::Loading);
                true
            } else {
                false
            }
        };

        if should_spawn {
            let cache = self.clone();
            let url_owned = key.to_string();
            let waker_owned = waker.clone();
            thread::spawn(move || {
                let decoded = fetch_and_decode(&cache.agent, &url_owned);
                {
                    let mut guard = cache.inner.lock().unwrap();
                    guard.inflight.remove(&url_owned);
                    let entry = match decoded {
                        Some(bmp) => ImageEntry::Ready(bmp),
                        None => ImageEntry::Failed,
                    };
                    guard.entries.insert(url_owned.clone(), entry);
                    guard.order.push_back(url_owned);
                    while guard.order.len() > MAX_CACHED_IMAGES {
                        if let Some(oldest) = guard.order.pop_front() {
                            guard.entries.remove(&oldest);
                        }
                    }
                }
                waker_owned.wake();
            });
        }
        ImageEntry::Loading
    }
}

impl Default for ImageCache {
    fn default() -> Self {
        Self::new()
    }
}

fn fetch_and_decode(agent: &Agent, url: &str) -> Option<Bitmap> {
    let mut resp = agent
        .get(url)
        .header(
            "User-Agent",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        )
        .call()
        .ok()?;
    let mut bytes = Vec::new();
    resp.body_mut()
        .as_reader()
        .take(MAX_IMAGE_BYTES as u64)
        .read_to_end(&mut bytes)
        .ok()?;
    decode_bitmap(&bytes)
}

fn decode_bitmap(bytes: &[u8]) -> Option<Bitmap> {
    if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        Bitmap::from_png(bytes).ok()
    } else if bytes.starts_with(&[0xFF, 0xD8, 0xFF]) {
        Bitmap::from_jpeg(bytes).ok()
    } else if bytes.len() >= 12 && &bytes[0..4] == b"RIFF" && &bytes[8..12] == b"WEBP" {
        Bitmap::from_webp(bytes).ok()
    } else {
        Bitmap::from_png(bytes)
            .or_else(|_| Bitmap::from_jpeg(bytes))
            .or_else(|_| Bitmap::from_webp(bytes))
            .ok()
    }
}
