import Cookies from 'js-cookie';

const API_BASE_URL = 'https://vm.deklenn.dev';
const API_KEY = process.env.NEXT_PUBLIC_API_KEY || '';

export interface OwnedPrinting {
  scryfall_id: string | null;
  set_code: string | null;
  set_name: string | null;
  collector_number: string | null;
  quantity: number;
}

export interface Card {
  card_name: string;
  type_line: string;
  quantity: number;
  printings?: OwnedPrinting[];
  [key: string]: any;
}

export interface Printing {
  scryfall_id: string;
  set_code: string;
  set_name: string;
  collector_number: string;
  rarity: string;
  released_at: string | null;
  lang: string;
  image_uri: string | null;
  scryfall_uri: string | null;
  quantity: number;
}

export interface PrintingsResponse {
  printings: Printing[];
  unspecified_quantity: number;
}

export async function registerUser(username: string, password: string, discord: string): Promise<any> {
  const response = await fetch(`${API_BASE_URL}/register_user`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': API_KEY,
    },
    body: JSON.stringify({ username, password, discord }),
  });

  const data = await response.json();

  if (!response.ok) {
    throw new Error(data.detail || 'Registration failed');
  }

  return data;
}

export async function loginUser(username: string, password: string): Promise<string> {
  const response = await fetch(`${API_BASE_URL}/login_user`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-API-Key': API_KEY,
    },
    body: JSON.stringify({ username, password }),
  });

  if (!response.ok) {
    throw new Error('Invalid username or password');
  }

  const data = await response.json();
  return data.access_token;
}

async function fetchWithAuth(endpoint: string, options: RequestInit = {}) {
  const token = Cookies.get('authToken'); 
  
  const headers: HeadersInit = {
    'Content-Type': 'application/json',
    'X-API-Key': API_KEY,
    ...options.headers,
  };

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    headers,
    credentials: 'include',
  });

  if (response.status === 401) {
    Cookies.remove('authToken');
    if (typeof window !== 'undefined') {
      window.location.href = '/login';
    }
    throw new Error('Session expired: 401 Unauthorized');
  }

  if (!response.ok) {
    let errorMessage = `API error: ${response.status} ${response.statusText}`;
    try {
      const errorData = await response.json();
      if (errorData.detail) errorMessage = errorData.detail;
    } catch (e) {}
    throw new Error(errorMessage);
  }

  return response.json();
}

export async function fetchInventory(): Promise<Card[]> {
  const data = await fetchWithAuth('/get_inventory');
  const rawInventory = data.inventory || data.cards || (Array.isArray(data) ? data : []);

  return rawInventory.map((item: any) => ({
    ...item
  }));
}

export async function fetchPrintings(oracleId: string): Promise<PrintingsResponse> {
  const data = await fetchWithAuth(`/get_printings?oracle_id=${encodeURIComponent(oracleId)}`, {
    method: 'GET',
  });

  return {
    printings: data.printings || [],
    unspecified_quantity: data.unspecified_quantity || 0,
  };
}

export async function fetchCards(filters: Record<string, any>): Promise<Card[]> {
  const data = await fetchWithAuth('/search_cards', {
    method: 'POST',
    body: JSON.stringify(filters),
  });

  const rawCards = data.cards || (Array.isArray(data) ? data : []);

  return rawCards.map((card: any) => ({
    ...card
  }));
}


export async function updatePreference(preference: {
  oracle_id: string;
  status: string;
  tag?: string;
  notes?: string;
}): Promise<any> {
  return fetchWithAuth('/set_preference', {
    method: 'POST',
    body: JSON.stringify(preference),
  });
}

export async function removePreference(preference: {
  oracle_id: string;
  status: string;
  tag?: string;
}): Promise<any> {
  return fetchWithAuth('/remove_preference', {
    method: 'POST',
    body: JSON.stringify(preference),
  });
}

export async function fetchPreferences(): Promise<any[]> {
  try {
    const data = await fetchWithAuth('/get_preferences', {
      method: 'GET',
    });
    
    return Array.isArray(data) ? data : (data.preferences || []);
  } catch (error) {
    console.error('Failed to fetch preferences:', error);
    return [];
  }
}

export interface CardInput {
  name: string;
  quantity: number;
  set_code?: string;
  collector_number?: string;
}

export interface CardResponse {
  status: 'success' | 'error';
  message?: string;
  errors?: string[];
}

export async function addCard(card: CardInput): Promise<CardResponse> {
  console.log(JSON.stringify(card));
  return fetchWithAuth('/add_card', {
    method: "POST",
    body: JSON.stringify( card ),
  });
}

export async function removeCard(card: CardInput): Promise<CardResponse> {
  return fetchWithAuth('/remove_card', {
    method: "POST",
    body: JSON.stringify( card ),
  });
}

export interface BulkCardInput {
  name: string;
  quantity: number;
  set_code?: string;
  collector_number?: string;
}

export interface BulkResponse {
  status: 'success' | 'error';
  message?: string;
  errors?: string[];
}

export async function addBulk(cards: BulkCardInput[]): Promise<BulkResponse> {
  console.log(JSON.stringify(cards));
  return fetchWithAuth('/add_bulk', {
    method: "POST",
    body: JSON.stringify({ cards }),
  });
}

export async function removeBulk(cards: BulkCardInput[]): Promise<BulkResponse> {
  return fetchWithAuth('/remove_bulk', {
    method: "POST",
    body: JSON.stringify({ cards }),
  });
}

export interface RankedCard extends Card {
  oracle_id: string;
  rating: number;
  comparisons: number;
  wins: number;
  losses: number;
  rank?: number;
}

export interface RankingPairState {
  phase: 'initial' | 'refinement';
  complete: boolean;
  total_cards: number;
  seen_cards: number;
  total_comparisons: number;
  cards: RankedCard[];
}

export interface RankingSession
  extends RankingPairState {
  status: 'success';
  ranking: RankedCard[];
}

export interface RankingComparisonResponse {
  status: 'success';
  updated: RankedCard[];
  next: RankingPairState;
}

export async function fetchRankingSession():
  Promise<RankingSession> {
  return fetchWithAuth('/ranking_session', {
    method: 'GET',
  });
}

export async function submitRankingChoice(
  winnerOracleId: string,
  loserOracleId: string
): Promise<RankingComparisonResponse> {
  return fetchWithAuth('/compare_ranking', {
    method: 'POST',
    body: JSON.stringify({
      winner_oracle_id: winnerOracleId,
      loser_oracle_id: loserOracleId,
    }),
  });
}

export async function resetRankings():
  Promise<{
    status: 'success';
    message: string;
  }> {
  return fetchWithAuth('/reset_rankings', {
    method: 'POST',
  });
}