"""Schema and default Ozon sourcing plans for the local pilot."""
import json

MAX_ITEMS = 500

DEFAULT_CATEGORIES = (
    ('家居收纳', ['抽屉分隔板', '桌面收纳盒']),
    ('清洁工具', ['窄缝清洁刷', '超细纤维清洁布']),
    ('桌面理线', ['自粘理线夹', '魔术贴理线带']),
    ('家具保护', ['自粘毛毡家具脚垫', '椅脚硅胶保护套']),
    ('办公文具', ['文件分类标签贴', '桌面笔筒']),
    ('手工辅料', ['手工毛毡片', 'DIY 木质纽扣']),
    ('旅行收纳', ['旅行收纳袋', '便携鞋袋']),
    ('汽车内饰收纳', ['汽车后备箱收纳网袋', '车载纸巾收纳挂袋']),
    ('宠物清洁配件', ['宠物拾便袋收纳盒', '宠物毛发清洁刷']),
    ('园艺辅助用品', ['植物固定绑带', '园艺植物标签牌']),
    ('厨房收纳配件', ['水槽置物挂篮', '厨房抹布挂架']),
    ('运动收纳配件', ['瑜伽垫收纳绑带', '运动鞋收纳袋']),
)


def init_sourcing(cur):
    cur.execute('''CREATE TABLE IF NOT EXISTS pilot_sourcing_settings (
        setting_key VARCHAR(64) PRIMARY KEY
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''')
    cur.execute('''CREATE TABLE IF NOT EXISTS pilot_categories (
        id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(80) NOT NULL UNIQUE, keywords JSON NOT NULL,
        min_price DECIMAL(12,4) NOT NULL, max_price DECIMAL(12,4),
        max_moq INT UNSIGNED, exclude_words JSON NOT NULL, item_limit SMALLINT UNSIGNED NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''')
    cur.execute("SHOW COLUMNS FROM pilot_categories LIKE 'item_limit'")
    if cur.fetchone()['Type'].lower().startswith('tinyint'):
        cur.execute('ALTER TABLE pilot_categories MODIFY item_limit SMALLINT UNSIGNED NOT NULL')
    cur.execute('''CREATE TABLE IF NOT EXISTS pilot_sourcing_runs (
        run_id CHAR(32) PRIMARY KEY, category_id INT UNSIGNED NOT NULL,
        config_json JSON NOT NULL, started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''')
    cur.execute('''CREATE TABLE IF NOT EXISTS pilot_sourcing_items (
        run_id CHAR(32) NOT NULL, offer_id VARCHAR(20) NOT NULL, keyword VARCHAR(120) NOT NULL,
        url VARCHAR(255) NOT NULL, title VARCHAR(500) NOT NULL, image_url VARCHAR(2000),
        card_price VARCHAR(80), card_moq INT UNSIGNED, card_moq_unit VARCHAR(8),
        detail_state VARCHAR(24) NOT NULL, decision VARCHAR(15) NOT NULL,
        captured_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (run_id, offer_id), FOREIGN KEY (run_id) REFERENCES pilot_sourcing_runs(run_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''')
    cur.execute("INSERT IGNORE INTO pilot_sourcing_settings VALUES ('default_categories_v1')")
    if cur.rowcount:
        cur.executemany('''INSERT IGNORE INTO pilot_categories
            (name,keywords,min_price,exclude_words,item_limit) VALUES (%s,%s,0,'[]',5)''',
            [(name, json.dumps(words, ensure_ascii=False)) for name, words in DEFAULT_CATEGORIES])
