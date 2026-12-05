CREATE TABLE IF NOT EXISTS users (
	id INT AUTO_INCREMENT PRIMARY KEY,
	username VARCHAR(50) UNIQUE NOT NULL,
	password_hash VARCHAR(255) NOT NULL
);

CREATE TABLE IF NOT EXISTS ref_cards (
	oracle_id VARCHAR(36) NOT NULL,
    card_name VARCHAR(255) NOT NULL,
    type_line VARCHAR(255) NOT NULL,
    mana_cost INT DEFAULT 0 NOT NULL,
    rarity VARCHAR(20) NOT NULL,
	text_box TEXT,
	power VARCHAR(10),
	toughness VARCHAR(10),
	w BOOLEAN DEFAULT 0,
	u BOOLEAN DEFAULT 0,
	b BOOLEAN DEFAULT 0,
	r BOOLEAN DEFAULT 0,
	g BOOLEAN DEFAULT 0,

	PRIMARY KEY (oracle_id)
);

CREATE TABLE IF NOT EXISTS inventory (
	id INT AUTO_INCREMENT,
	user_id INT NOT NULL,
	oracle_id VARCHAR(36) NOT NULL,
	quantity INT DEFAULT 1 NOT NULL,
	
	PRIMARY KEY (id),
	CONSTRAINT owned_by FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
	CONSTRAINT card_info FOREIGN KEY (oracle_id) REFERENCES ref_cards(oracle_id),
	CONSTRAINT user_card_id UNIQUE (user_id, oracle_id),
	CONSTRAINT positive_cards CHECK (quantity > 0)
);

-- 2026-03-23
CREATE TABLE IF NOT EXISTS meta_data (
    meta_key VARCHAR(50) PRIMARY KEY,
    meta_value VARCHAR(100)
);

-- 2026-03-24
CREATE TABLE IF NOT EXISTS trade_preferences (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    oracle_id VARCHAR(36) DEFAULT NULL, -- NULL means general preference
    tag VARCHAR(50) DEFAULT NULL, -- General title for preference
    notes TEXT, -- User notes about this preference
    trade_status ENUM('for_trade', 'looking_for', 'not_for_trade') NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id),
    UNIQUE KEY unique_user_pref (user_id, oracle_id, tag)
);

-- 2026-06-18
ALTER TABLE users
ADD discord_handle VARCHAR(100),
ADD discord_id VARCHAR(50) UNIQUE DEFAULT NULL,
ADD is_active BOOLEAN DEFAULT 0;

-- 2026-06-18
CREATE TABLE IF NOT EXISTS pending_users (
    verify_token VARCHAR(32) PRIMARY KEY,
    username VARCHAR(50) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    discord_handle VARCHAR(100) NOT NULL,
    discord_id VARCHAR(50) DEFAULT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2026-06-18
ALTER TABLE trade_preferences ADD UNIQUE KEY unique_user_card (user_id, oracle_id);

-- 2026-06-25
ALTER TABLE users ADD COLUMN is_dummy TINYINT(1) DEFAULT 0;

-- 2026-08-01
CREATE TABLE IF NOT EXISTS card_rankings (
    user_id INT NOT NULL,
    oracle_id VARCHAR(36) NOT NULL,
    rating DOUBLE NOT NULL DEFAULT 1500,
    comparisons INT UNSIGNED NOT NULL DEFAULT 0,
    wins INT UNSIGNED NOT NULL DEFAULT 0,
    losses INT UNSIGNED NOT NULL DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id, oracle_id),
    CONSTRAINT ranking_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
	CONSTRAINT ranking_card FOREIGN KEY (oracle_id) REFERENCES ref_cards(oracle_id),

    INDEX idx_card_rankings_user_rating (user_id, rating)
);

-- 2026-08-01
CREATE TABLE IF NOT EXISTS card_rank_comparisons (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    card_a_oracle_id VARCHAR(36) NOT NULL,
    card_b_oracle_id VARCHAR(36) NOT NULL,
    preferred_oracle_id VARCHAR(36) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

	CONSTRAINT unique_user_card_pair UNIQUE (user_id, card_a_oracle_id,card_b_oracle_id),
    CONSTRAINT comparison_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT comparison_card_a FOREIGN KEY (card_a_oracle_id) REFERENCES ref_cards(oracle_id),
    CONSTRAINT comparison_card_b FOREIGN KEY (card_b_oracle_id) REFERENCES ref_cards(oracle_id),
    CONSTRAINT comparison_preferred_card FOREIGN KEY (preferred_oracle_id) REFERENCES ref_cards(oracle_id),

    INDEX idx_comparison_user_pair (user_id, card_a_oracle_id, card_b_oracle_id),
    INDEX idx_comparison_user_date (user_id, created_at)
);

-- 2026-12-04
CREATE TABLE IF NOT EXISTS ref_printings (
    scryfall_id VARCHAR(36) NOT NULL,
    oracle_id VARCHAR(36) NOT NULL,
    set_code VARCHAR(10) NOT NULL,
    set_name VARCHAR(255) NOT NULL,
    collector_number VARCHAR(20) NOT NULL,
    rarity VARCHAR(20) NOT NULL,
    released_at DATE,
    lang VARCHAR(5) NOT NULL DEFAULT 'en',
    image_uri VARCHAR(512),
    scryfall_uri VARCHAR(512),

    PRIMARY KEY (scryfall_id),
    CONSTRAINT printing_card FOREIGN KEY (oracle_id) REFERENCES ref_cards(oracle_id),
    INDEX idx_printings_oracle (oracle_id),
    INDEX idx_printings_set_number (set_code, collector_number)
);

-- 2026-12-04
ALTER TABLE inventory
    ADD COLUMN scryfall_id VARCHAR(36) DEFAULT NULL AFTER oracle_id,
    ADD COLUMN printing_key VARCHAR(36) AS (COALESCE(scryfall_id, '')) STORED,
    ADD CONSTRAINT card_printing FOREIGN KEY (scryfall_id) REFERENCES ref_printings(scryfall_id),
    ADD CONSTRAINT user_card_printing UNIQUE (user_id, oracle_id, printing_key);

-- 2026-12-04
ALTER TABLE inventory DROP INDEX user_card_id;