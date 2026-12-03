"""Definições de cartas, disfarces de armadilha e modificadores de sala."""


# Slots disponíveis para itens equipados em criaturas (1 item por slot).
CREATURE_ITEM_SLOTS = ('weapon', 'helmet', 'armor', 'pants', 'boots')

# Criaturas com forma bestial não podem receber itens equipados.
# O Lobisomem é a exceção natural: a Adaga do Crepúsculo foi feita para ele.
BEAST_CREATURE_IDS = frozenset({
    'dragao', 'leviatan', 'apofis', 'fenix', 'medusa', 'lobisomem_crepusculo',
})

# O Kit Médico só cura criaturas vivas: bestas, mortos-vivos e noturnos
# amaldiçoados ficam de fora (o motor usa esta lista ao validar o alvo).
KIT_MEDICO_INVALID_TARGET_IDS = BEAST_CREATURE_IDS | frozenset({
    'zumbi', 'vampiro', 'vampiro_wers', 'vampiro_tayler',
})

# Ouro inicial por jogador em cada partida.
STARTING_GOLD = 100

# Recompensa em ouro: cada criatura caçável declara seu próprio campo
# `bounty` na definição da carta (0/ausente = não paga recompensa).
# O motor lê o campo da instância em campo, com fallback para esta definição.


# Registro central das habilidades implementadas no motor.
# As cartas referenciam esses IDs em `ability`; o cliente usa `trigger` e
# `ability_text` para mostrar o efeito no modal de detalhes.
ABILITIES = {
    'undead_return': {
        'name': 'Volta dos Mortos',
        'trigger': 'Ao morrer por ataque',
        'text': 'O Zumbi volta para a mão de quem o jogou em campo. Se morrer pela luz do sol, vai para o cemitério.',
    },
    'ninfa_sacrifice': {
        'name': 'Sacrifício da Ninfa',
        'trigger': 'Ao morrer em combate',
        'text': 'O dano restante que iria para a próxima carta na linha de fogo vira cura nas cartas seguintes, até a vida padrão delas.',
    },
    'dragon_burn': {
        'name': 'Queimadura Dragônica',
        'trigger': 'Ao atacar',
        'text': 'Todas as cartas do alvo sofrem 50 de dano por fogo em 2 turnos.',
    },
    'medusa_petrify': {
        'name': 'Olhar de Pedra',
        'trigger': 'Ao atacar',
        'text': 'Petrifica as cartas de ataque do alvo, que ficam impedidas de atacar na próxima vez em que for o turno delas. 2 usos; reviver reseta a cota.',
    },
    'phoenix_rebirth': {
        'name': 'Renascimento',
        'trigger': 'Ao morrer',
        'text': 'Deixa um Ovo de Fênix no inventário do dono. Em 10 turnos a Fênix volta com metade da vida, uma única vez. Se o ovo for perdido, revivida ou o dono derrotado, não renasce.',
    },
}


CARDS = {
    # Criaturas
    # - Tropas
    "elfo": {
        "id": "elfo",
        "name": "Elfo",
        "type": "creature",
        "life": 512, 
        "attack": 50,
        "count": 50, 
        "description": "Tropa (50⚔️ / 512❤️). Em campo: habilita Oráculo se estiver em defesa. Não ataca outros elfos."
    },
    "mago": {
        "id": "mago",
        "name": "Mago",
        "type": "creature", 
        "life": 512, 
        "attack": 50, 
        "count": 50, 
        "description": "Tropa (50⚔️ / 512❤️). Em campo (ataque ou defesa): permite lançar feitiços da mão (1 feitiço por turno)."
    },
    "orc": {
        "id": "orc",
        "name": "Orc",
        "type": "creature",
        "life": 512,
        "attack": 60,
        "count": 50,
        "description": "Tropa bruta (60⚔️ / 512❤️). Sinergia com Clava do Orc (+50⚔️ por orc em bases de ataque, máx. 3)."
    },
    "zumbi": {
        "id": "zumbi",
        "name": "Zumbi",
        "type": "creature",
        "life": 100,
        "attack": 25,
        "count": 50,
        "ability": "undead_return",
        "ability_name": ABILITIES["undead_return"]["name"],
        "trigger": ABILITIES["undead_return"]["trigger"],
        "ability_text": ABILITIES["undead_return"]["text"],
        "description": "Criatura noturna fraca (25⚔️ / 100❤️). Se morrer por ATAQUE, volta para a mão de quem a jogou em campo; se morrer pela luz do sol, vai para o cemitério (salvo proteção solar).",
        "dies_daylight": True
    },
    "centauro": {
        "id": "centauro",
        "name": "Centauro", 
        "type": "creature", 
        "life": 512, 
        "attack": 70, 
        "count": 50, 
        "description": "Tropa (70⚔️ / 512❤️). Pode ser chamada em grupo (Chamar Centauros com 2+). Super Centauro pode roubar centauros em campo."
    },
    "ninfa": {
        "id": "ninfa",
        "name": "Ninfa",
        "type": "creature",
        "life": 512,
        "attack": 30,
        "count": 35,
        "ability": "ninfa_sacrifice",
        "ability_name": ABILITIES["ninfa_sacrifice"]["name"],
        "trigger": ABILITIES["ninfa_sacrifice"]["trigger"],
        "ability_text": ABILITIES["ninfa_sacrifice"]["text"],
        "description": "Espírito da natureza (30⚔️ / 512❤️). Ao morrer em combate, o dano restante que seguiria para a próxima carta na linha de fogo vira cura para as cartas seguintes, até a vida padrão delas. também tem sinergia com Peitoral de Carvalho.",
    },
    "vampiro": {
        "id": "vampiro", 
        "name": "Vampiro", 
        "type": "creature", 
        "life": 512, 
        "attack": 75, 
        "count": 1, 
        "bounty": 60,
        "description": "Criatura noturna rara (75⚔️ / 512❤️). Morre com a luz do dia sem proteção solar.", 
        "dies_daylight": True
    },
    
    # -- Especiais
    "vampiro_wers": {
        "id": "vampiro_wers", 
        "name": "Vampiro - Benjamim Wers", 
        "type": "creature", 
        "life": 512, 
        "attack": 250, 
        "count": 1, 
        "bounty": 90,
        "description": "Lenda (250⚔️ / 512❤️). Noturno (morre de dia sem proteção). Ao entrar em jogo: destrói centauros inimigos em campo e cura o dono com a vida deles.", 
        "dies_daylight": True
    },
    "vampiro_tayler": {
        "id": "vampiro_tayler", 
        "name": "Vampiro - Necrothic Tayler", 
        "type": "creature", 
        "life": 512, 
        "attack": 100, 
        "count": 1, 
        "bounty": 80,
        "description": "Lenda (100⚔️ / 512❤️). Noturno. Ao atacar: rouba vida do oponente para curar o dono. Usado no Ritual Amor com Ninfa Belly Lorem.", 
        "dies_daylight": True
    },

    "ninfa_lorem": {
        "id": "ninfa", 
        "name": "Ninfa - Belly Lorem", 
        "type": "creature", 
        "life": 512, 
        "attack": 128, 
        "count": 1, 
        "bounty": 60,
        "description": "Lenda (128⚔️ / 512❤️). Enquanto em campo, o dono é imune a rituais hostis. Usada no Ritual Amor com Vampiro Necrothic Tayler."
    },
    
    # - Mestres
    "rei_mago": {
        "id": "rei_mago", 
        "name": "Rei Mago", 
        "type": "creature", 
        "life": 1250, 
        "attack": 512, 
        "count": 1, 
        "bounty": 100,
        "description": "Mestre (512⚔️ / 1250❤️). Conta como mago para feitiços; pode bloquear magos rivais e lançar feitiços sem a carta (regras especiais de lenda)."
    },
    "mago_negro": {
        "id": "mago_negro", 
        "name": "Mago Negro", 
        "type": "creature", 
        "life": 1250, 
        "attack": 510, 
        "count": 1, 
        "bounty": 100,
        "description": "Mestre (510⚔️ / 1250❤️). Conta como mago. Não se subordina ao Rei Mago. Usado em rituais (Caos, 157) sem precisar da carta de ritual em alguns casos."
    },
    
    "apollo": {
        "id": "apollo", 
        "name": "Apollo", 
        "type": "creature", 
        "life": 1500, 
        "attack": 600, 
        "count": 1,
        "bounty": 80,
        "ability": "apollo_guard",
        "apollo_guard_threshold": 1000,
        "description": "Guardião (600⚔️ / 1500❤️). Em DEFESA: se um golpe com menos de 1000 de poder o atingir, o JOGADOR cura o valor total do golpe e Apollo sofre só metade do dano."
    },
    
    # - Bestas
    "dragao": {
        "id": "dragao",
        "name": "Dragão",
        "type": "creature",
        "life": 1500,
        "attack": 250,
        "count": 12,
        "bounty": 40,
        "ability": "dragon_burn",
        "ability_name": ABILITIES["dragon_burn"]["name"],
        "trigger": ABILITIES["dragon_burn"]["trigger"],
        "ability_text": ABILITIES["dragon_burn"]["text"],
        "beast_form": True,
        "description": "Besta (250⚔️ / 1500❤️). Ao atacar, todas as cartas do alvo ficam queimando: 50❤️ de dano por 2 turnos. Bestas não equipam itens.",
    },
    "leviatan": {
        "id": "leviatan", 
        "name": "Leviatã", 
        "type": "creature", 
        "life": 5000, 
        "attack": 1024, 
        "count": 1,
        "bounty": 300,
        "beast_form": True,
        "description": "Titã (1024⚔️ / 5000❤️). Carta única colossal — só entra no baralho se lendas estiverem ativas. Bestas não equipam itens."
    },
    "apofis": {
        "id": "apofis", 
        "name": "Apofis", 
        "type": "creature", 
        "life": 5000, 
        "attack": 1250, 
        "count": 1,
        "bounty": 250,
        "beast_form": True,
        "description": "Rei do Caos (1250⚔️ / 5000❤️). Pode anular armadilhas/magias rivais. Peça de Ritual 157 e Ritual do Caos. Forma bestial: não equipa itens."
    },
    "fenix": {
        "id": "fenix",
        "name": "Fênix",
        "type": "creature",
        "life": 5000,
        "attack": 1500,
        "count": 1,
        "bounty": 300,
        "ability": "phoenix_rebirth",
        "ability_name": ABILITIES["phoenix_rebirth"]["name"],
        "trigger": ABILITIES["phoenix_rebirth"]["trigger"],
        "ability_text": ABILITIES["phoenix_rebirth"]["text"],
        "beast_form": True,
        "description": "Ave lendária (1500⚔️ / 5000❤️). Ação toggle_time: alterna dia↔noite (1× por turno). Ao morrer, deixa um Ovo de Fênix no inventário do dono: renasce em 10 turnos com metade da vida, uma única vez. Se o ovo for perdido, revivida ou o dono derrotado, não renasce."
    },

    "medusa": {
        "id": "medusa",
        "name": "Medusa",
        "type": "creature",
        "life": 1024,
        "attack": 512,
        "count": 1,
        "bounty": 120,
        "ability": "medusa_petrify",
        "ability_name": ABILITIES["medusa_petrify"]["name"],
        "trigger": ABILITIES["medusa_petrify"]["trigger"],
        "ability_text": ABILITIES["medusa_petrify"]["text"],
        "beast_form": True,
        "description": "Lenda (512⚔️ / 1024❤️). Ao atacar, petrifica todas as cartas de ataque do alvo: elas não podem atacar na próxima vez em que for o turno delas. 2 usos por Medusa; reviver do cemitério reseta a cota."
    },
    
    "profeta": {
        "id": "profeta", 
        "name": "Profeta", 
        "type": "creature", 
        "life": 256, 
        "attack": 50, 
        "count": 2, 
        "bounty": 50,
        "description": "Suporte (50⚔️ / 256❤️). Habilidade Profetizar: amaldiçoa uma criatura visível para morrer em 2 rodadas (se o dono do Profeta cair, a maldição pode cair)."
    },
    
    "super_centauro": {
        "id": "super_centauro", 
        "name": "Super Centauro", 
        "type": "creature", 
        "life": 600, 
        "attack": 256, 
        "count": 5, 
        "bounty": 30,
        "description": "Elite (256⚔️ / 600❤️). Ataques diretos; pode encantar e roubar centauros inimigos que estejam em campo para a sua mão."
    },
    
    # Itens/Espadas
    "lamina_almas": {
        "id": "lamina_almas", 
        "name": "Lâmina das Almas", 
        "type": "weapon", 
        "attack": 0, 
        "count": 1, 
        "description": "Arma (0⚔️ base). Só equipável em Elfo, Magos ou Vampiros (Tayler/Wers). Copia o ataque de uma carta do cemitério ao equipar/usar."
    },

    "espada_madeira": {
        "id": "espada_madeira",
        "name": "Espada de Madeira",
        "type": "weapon",
        "attack": 128,
        "count": 40,
        "description": "Arma comum (+128⚔️). Equipe em uma criatura para somar o ataque dela; na mão não faz nada."
    },
    "espada_ferro": {
        "id": "espada_ferro",
        "name": "Espada de Ferro",
        "type": "weapon",
        "attack": 256,
        "count": 35,
        "description": "Arma comum (+256⚔️). Equipe em uma criatura para somar o ataque dela; na mão não faz nada."
    },
    "katana": {
        "id": "katana",
        "name": "Katana",
        "type": "weapon",
        "attack": 512,
        "count": 18,
        "description": "Arma incomum (+512⚔️). Equipe em uma criatura para somar o ataque dela; na mão não faz nada."
    },

    "clava_orc": {
        "id": "clava_orc",
        "name": "Clava do Orc",
        "type": "weapon",
        "attack": 350,
        "count": 22,
        "ability": "orc_club",
        "orc_bonus": 50,
        "orc_bonus_cap": 3,
        "description": "Arma (350⚔️ base). +50⚔️ por Orc nas bases de ATAQUE do dono (máx. 3 orcs = +150). Bônus é dinâmico."
    },
    "cajado_mago_negro": {
        "id": "cajado_mago_negro",
        "name": "Cajado do Mago Negro",
        "type": "weapon",
        "attack": 100,
        "count": 12,
        "ability": "dark_staff",
        "spell_power": 256,
        "equip_races": ["mago", "mago_negro", "rei_mago"],
        "description": "Arma (100⚔️). Só Magos (mago / mago_negro / rei_mago). Feitiços de cura/buff do dono ganham +256 de poder."
    },
    "adaga_crepusculo": {
        "id": "adaga_crepusculo",
        "name": "Adaga do Crepúsculo",
        "type": "weapon",
        "attack": 150,
        "day_attack": 150,
        "night_attack": 600,
        "count": 14,
        "ability": "crepusculo_dagger",
        "werewolf_only": True,
        "description": "Arma só para Lobisomem do Crepúsculo. De DIA: 150⚔️. De NOITE: 600⚔️. O valor muda com o ciclo automaticamente."
    },
    
    "blade_vampires": {
        "id": "blade_vampires", 
        "name": "Blade of Vampires", 
        "type": "weapon", 
        "attack": 1500, 
        "count": 1, 
        "description": "Arma lendária (+1500⚔️). Só Vampiro Tayler ou Wers. Ataques podem marcar o oponente como noturno (vulnerável ao sol)."
    },
    "blade_dragons": {
        "id": "blade_dragons", 
        "name": "Blade of Dragons", 
        "type": "weapon", 
        "attack": 1500, 
        "count": 1, 
        "description": "Arma lendária (+1500⚔️). Só Elfo ou Vampiros (Tayler/Wers). Pode banir criaturas do cemitério (sem reviver/invocar)."
    },
    
    # Armaduras/Equipamentos
    "capacete_trevas": {
        "id": "capacete_trevas", 
        "name": "Capacete das Trevas", 
        "type": "armor",
        "slot": "helmet",
        "protection": 300, 
        "count": 20,
        "daylight_protect": True,
        "description": "Armadura slot capacete (+300 proteção/vida na criatura). Protege criaturas dies_daylight da morte solar quando equipada nelas."
    },
    "capacete_sentinela": {
        "id": "capacete_sentinela",
        "name": "Capacete da Sentinela",
        "type": "armor",
        "slot": "helmet",
        "protection": 180,
        "count": 18,
        "ability": "first_hit_reduce",
        "first_hit_reduce": 80,
        "description": "Slot capacete. Equipado em uma criatura: +180 vida. Na mão não faz nada."
    },
    "peitoral_carvalho": {
        "id": "peitoral_carvalho",
        "name": "Peitoral de Carvalho",
        "type": "armor",
        "slot": "armor",
        "protection": 350,
        "count": 16,
        "ability": "nature_ward",
        "spell_resist_races": ["elfo", "ninfa", "ninfa_lorem"],
        "description": "Slot peitoral. Equipado em uma criatura: +350 vida; em Elfo/Ninfa concede ward (ignora o próximo feitiço hostil). Na mão não protege."
    },
    "peitoral_ferro": {
        "id": "peitoral_ferro",
        "name": "Peitoral de Ferro",
        "type": "armor",
        "slot": "armor",
        "protection": 220,
        "count": 25,
        "armor_set": "ferro",
        "description": "Slot peitoral. Equipado na criatura: +220 vida. Peça da Armadura de Ferro. Na mão não protege."
    },
    "capacete_ferro": {
        "id": "capacete_ferro",
        "name": "Capacete de Ferro",
        "type": "armor",
        "slot": "helmet",
        "protection": 180,
        "count": 20,
        "armor_set": "ferro",
        "description": "Slot capacete. Equipado na criatura: +180 vida. Peça da Armadura de Ferro. Na mão não protege."
    },
    "calcas_ferro": {
        "id": "calcas_ferro",
        "name": "Calças de Ferro",
        "type": "armor",
        "slot": "pants",
        "protection": 140,
        "count": 20,
        "armor_set": "ferro",
        "description": "Slot calças. Equipado na criatura: +140 vida. Peça da Armadura de Ferro. Na mão não protege."
    },
    "botas_ferro": {
        "id": "botas_ferro",
        "name": "Botas de Ferro",
        "type": "armor",
        "slot": "boots",
        "protection": 100,
        "count": 20,
        "armor_set": "ferro",
        "description": "Slot botas. Equipado na criatura: +100 vida. Peça da Armadura de Ferro. Na mão não protege."
    },
    "calcas_marcha": {
        "id": "calcas_marcha",
        "name": "Calças da Marcha",
        "type": "armor",
        "slot": "pants",
        "protection": 150,
        "count": 18,
        "ability": "damage_flat_reduce",
        "damage_flat_reduce": 40,
        "description": "Slot calças. Equipado em uma criatura: +150 vida. Na mão não protege."
    },
    "botas_andarilho": {
        "id": "botas_andarilho",
        "name": "Botas do Andarilho",
        "type": "armor",
        "slot": "boots",
        "protection": 80,
        "count": 14,
        "ability": "free_swap",
        "description": "Slot botas. Equipado em uma criatura: +80 vida. Na mão não protege."
    },
    "botas_guerra": {
        "id": "botas_guerra",
        "name": "Botas de Guerra",
        "type": "armor",
        "slot": "boots",
        "protection": 120,
        "count": 16,
        "description": "Equipado em uma criatura: +120 vida. Na mão não protege."
    },
    "manto_eclipse": {
        "id": "manto_eclipse",
        "name": "Manto do Eclipse",
        "type": "armor",
        "slot": "armor",
        "protection": 200,
        "count": 10,
        "daylight_protect": True,
        "ability": "eclipse_cloak",
        "description": "Slot peitoral. Equipado em uma criatura: +200 proteção e proteção solar (noturnos não morrem ao tomar sol). Na mão não protege."
    },
    "capacete_crepusculo": {
        "id": "capacete_crepusculo",
        "name": "Capacete do Crepúsculo",
        "type": "armor",
        "slot": "helmet",
        "protection": 200,
        "count": 12,
        "daylight_protect": True,
        "armor_set": "crepusculo",
        "description": "Slot capacete. Equipado na criatura: +200 vida e proteção solar. Peça da Armadura do Crepúsculo."
    },
    "peitoral_crepusculo": {
        "id": "peitoral_crepusculo",
        "name": "Peitoral do Crepúsculo",
        "type": "armor",
        "slot": "armor",
        "protection": 260,
        "count": 12,
        "daylight_protect": True,
        "armor_set": "crepusculo",
        "description": "Slot peitoral. Equipado na criatura: +260 vida e proteção solar. Peça da Armadura do Crepúsculo."
    },
    "calcas_crepusculo": {
        "id": "calcas_crepusculo",
        "name": "Calças do Crepúsculo",
        "type": "armor",
        "slot": "pants",
        "protection": 160,
        "count": 12,
        "daylight_protect": True,
        "ability": "damage_flat_reduce",
        "damage_flat_reduce": 35,
        "armor_set": "crepusculo",
        "description": "Slot calças. Equipado na criatura: +160 vida, proteção solar e -35 de dano por golpe. Peça da Armadura do Crepúsculo."
    },
    "botas_crepusculo": {
        "id": "botas_crepusculo",
        "name": "Botas do Crepúsculo",
        "type": "armor",
        "slot": "boots",
        "protection": 120,
        "count": 12,
        "daylight_protect": True,
        "armor_set": "crepusculo",
        "description": "Slot botas. Equipado na criatura: +120 vida e proteção solar. Peça da Armadura do Crepúsculo."
    },

    # Lobisomem
    "lobisomem_crepusculo": {
        "id": "lobisomem_crepusculo",
        "name": "Lobisomem do Crepúsculo",
        "type": "creature",
        "life": 700,
        "attack": 40,
        "count": 18,
        "bounty": 25,
        "werewolf": True,
        "beast_form": True,
        "day_life": 700,
        "day_attack": 40,
        "night_life": 480,
        "night_attack": 170,
        "description": "Muda com o ciclo. DIA: 700❤️ / 40⚔️ (tanque). NOITE: 480❤️ / 170⚔️ (predador). Usa Adaga do Crepúsculo."
    },
    
    # Talismãs (não podem ser jogados, apenas segurados)
    "talisma_ordem": {
        "id": "talisma_ordem", 
        "name": "Talismã - Ordem", 
        "type": "talisman", 
        "count": 1, 
        "description": "Talismã (fica na mão; não se joga no board). Imunidade a efeitos de Caos."
    },
    "talisma_imortalidade": {
        "id": "talisma_imortalidade", 
        "name": "Talismã - Imortalidade", 
        "type": "talisman", 
        "count": 1, 
        "uses_left": 2,
        "description": "Talismã na mão. Ao morrer (vida 0), restaura vida e consome uso (começa com 2 usos). Oráculo inimigo pode anular."
    },
    "talisma_verdade": {
        "id": "talisma_verdade", 
        "name": "Talismã - Verdade", 
        "type": "talisman", 
        "count": 1, 
        "description": "Talismã na mão. Imunidade a feitiços e oráculos hostis."
    },
    "talisma_guerreiro": {
        "id": "talisma_guerreiro", 
        "name": "Talismã - Guerreiro", 
        "type": "talisman", 
        "count": 1, 
        "description": "Talismã na mão. Enquanto na mão: +1024 no poder de ataque do jogador ao atacar."
    },
    "talisma_sabedoria": {
        "id": "talisma_sabedoria", 
        "name": "Talismã - Sabedoria", 
        "type": "talisman", 
        "count": 1, 
        "description": "Talismã na mão (ou lista de talismãs). Permite 2 ações de JOGAR CARTA por turno (play ×2)."
    },
    
    # Runas
    "runa": {
        "id": "runa", 
        "name": "Runa", 
        "type": "rune",
        "count": 40, 
        "description": "Recurso na mão. 4 runas permitem invocar/reviver uma criatura do cemitério (ação revive). Mod no_runes desliga."
    },
    
    # Feitiços
    "feitico_cortes": {
        "id": "feitico_cortes", 
        "name": "Feitiço - Cortes", 
        "type": "spell", 
        "count": 2, 
        "description": "Requer mago em campo. +1024 de ataque em UMA criatura sua por 2 rodadas."
    },
    "feitico_duro_matar": {
        "id": "feitico_duro_matar", 
        "name": "Feitiço - Duro de matar", 
        "type": "spell", 
        "count": 2, 
        "description": "Requer mago. +1024 de 'defesa' ao jogador alvo por 2 rodadas (mitiga dano)."
    },
    "feitico_troca": {
        "id": "feitico_troca", 
        "name": "Feitiço - Troca", 
        "type": "spell", 
        "count": 2, 
        "description": "Requer mago. Inverte bases de ataque↔defesa do jogador alvo."
    },
    "feitico_comunista": {
        "id": "feitico_comunista", 
        "name": "Feitiço - Comunista", 
        "type": "spell", 
        "count": 2, 
        "description": "Requer mago. Devolve as mãos dos jogadores ao baralho (redistribui pressão de mão)."
    },
    "feitico_silencio": {
        "id": "feitico_silencio", 
        "name": "Feitiço - Silêncio", 
        "type": "spell", 
        "count": 2, 
        "description": "Requer mago. Nas próximas 2 rodadas, ataques não ativam armadilhas."
    },
    "feitico_para_sempre": {
        "id": "feitico_para_sempre", 
        "name": "Feitiço - Para Sempre", 
        "type": "spell", 
        "count": 2, 
        "description": "Requer mago. Remove a maldição noturna da Blade of Vampires."
    },
    "feitico_capitalista": {
        "id": "feitico_capitalista", 
        "name": "Feitiço - Capitalista", 
        "type": "spell", 
        "count": 2, 
        "description": "Requer mago. Troca cartas da mão com outro jogador."
    },
    "feitico_cura": {
        "id": "feitico_cura", 
        "name": "Feitiço - Cura", 
        "type": "spell", 
        "count": 10, 
        "description": "Requer mago. Cura 1024 de vida no jogador alvo (você ou aliado/oponente)."
    },
    "feitico_clareira_lua": {
        "id": "feitico_clareira_lua",
        "name": "Feitiço - Clareira da Lua",
        "type": "spell",
        "count": 6,
        "description": "Requer mago. Força NOITE imediatamente (beneficia noturnos e lobisomem)."
    },
    "feitico_julgamento_aurora": {
        "id": "feitico_julgamento_aurora",
        "name": "Feitiço - Julgamento da Aurora",
        "type": "spell",
        "count": 5,
        "description": "Requer mago. Destrói 1 criatura noturna visível (zumbi/vampiro/lobisomem/dies_daylight)."
    },
    "feitico_eco_grimorio": {
        "id": "feitico_eco_grimorio",
        "name": "Feitiço - Eco do Grimório",
        "type": "spell",
        "count": 3,
        "description": "Requer mago. Copia o efeito do último feitiço da partida (não copia a si mesmo)."
    },
    "feitico_selo_silencio": {
        "id": "feitico_selo_silencio",
        "name": "Feitiço - Selo de Silêncio Menor",
        "type": "spell",
        "count": 6,
        "description": "Requer mago. Seu PRÓXIMO ataque não ativa armadilhas (counter de Poço etc.)."
    },
    "kit_medico": {
        "id": "kit_medico",
        "name": "Kit Médico",
        "type": "item",
        "count": 60,
        "heal_amount": 512,
        "requires_mage": False,
        "consumable": True,
        "usable": True,
        "description": "Item consumível (1 por turno). Não requer mago: cura 512❤️ de uma criatura viva sua em campo. Não funciona em bestas, zumbis, vampiros ou lobisomens."
    },
    
    # Oraculo
    "oraculo_imortalidade": {
        "id": "oraculo_imortalidade", 
        "name": "Oráculo", 
        "type": "oracle", 
        "count": 1, 
        "description": "Requer Elfo em DEFESA. Anula Talismã da Imortalidade do alvo no ataque mortal e é consumido."
    },
    
    # Rituais (requerem condições específicas)
    "ritual_157": {
        "id": "ritual_157", 
        "name": "Ritual 157", 
        "type": "ritual", 
        "count": 1, 
        "description": "Ritual. Requer em campo: Apofis, Mago Negro, 2 zumbis e 2 elfos em defesa. Rouba todos os talismãs da mão do alvo."
    },
    "ritual_amor": {
        "id": "ritual_amor", 
        "name": "Ritual Amor", 
        "type": "ritual", 
        "count": 1, 
        "description": "Ritual. Requer Ninfa Belly Lorem + Vampiro Necrothic Tayler. Remove maldição do Profeta."
    },
    "ritual_chaos": {
        "id": "ritual_chaos",
        "name": "Ritual do Caos",
        "type": "ritual",
        "count": 1,
        "description": "Ritual. Requer Apofis + Mago Negro. Invoca efeito de Caos (anula proteções de Ordem se aplicável)."
    },

    # Armadilhas
    "armadilha_171": {
        "id": "armadilha_171", 
        "name": "Armadilha 171", 
        "type": "trap", 
        "count": 2, 
        "description": "Armadilha em defesa (disfarçada). Ao ser ativada por ataque: rouba a criatura/carta que deu o golpe crítico."
    },
    "armadilha_espelho": {
        "id": "armadilha_espelho", 
        "name": "Armadilha Espelho", 
        "type": "trap", 
        "count": 2, 
        "description": "Armadilha em defesa. Reflete o ataque (e efeitos mágicos associados) de volta ao agressor."
    },
    "armadilha_cheat": {
        "id": "armadilha_cheat", 
        "name": "Armadilha Cheat", 
        "type": "trap", 
        "count": 2, 
        "description": "Armadilha. Só à NOITE e com mago em campo: dobra o ataque recebido e redireciona ao próximo jogador."
    },
    "armadilha_poco": {
        "id": "armadilha_poco", 
        "name": "Armadilha - Poço Sem Fundo", 
        "type": "trap", 
        "count": 2, 
        "description": "Armadilha em defesa. Ao ser atacado: destrói TODAS as criaturas nas bases de ataque do agressor e vai ao cemitério; a armadilha se desativa."
    }
}

DISGUISE_OPTIONS = [
    {
        "id": "elfo",
        "name": "Elfo",
        "type": "creature",
        "life": 512, 
        "attack": 50,
        "count": 50, 
        "description": "Tropa (50⚔️ / 512❤️). Em campo: habilita Oráculo se estiver em defesa. Não ataca outros elfos."
    },
    {
        "id": "mago",
        "name": "Mago",
        "type": "creature", 
        "life": 512, 
        "attack": 50, 
        "count": 50, 
        "description": "Tropa (50⚔️ / 512❤️). Em campo (ataque ou defesa): permite lançar feitiços da mão (1 feitiço por turno)."
    },
    {
        "id": "orc",
        "name": "Orc",
        "type": "creature",
        "life": 512,
        "attack": 60,
        "count": 50,
        "description": "Tropa bruta (60⚔️ / 512❤️). Sinergia com Clava do Orc (+50⚔️ por orc em bases de ataque, máx. 3)."
    },
    {
        "id": "zumbi", 
        "name": "Zumbi",
        "type": "creature",
        "life": 100, 
        "attack": 25,
        "count": 50, 
        "description": "Criatura noturna fraca (25⚔️ / 100❤️). Se morrer por ATAQUE, volta para a mão de quem a jogou em campo; se morrer pela luz do sol, vai para o cemitério (salvo proteção solar).",
        "dies_daylight": True
    },
    {
        "id": "centauro",
        "name": "Centauro", 
        "type": "creature", 
        "life": 512, 
        "attack": 70, 
        "count": 50, 
        "description": "Tropa (70⚔️ / 512❤️). Pode ser chamada em grupo (Chamar Centauros com 2+). Super Centauro pode roubar centauros em campo."
    },
    {
        "id": "ninfa",
        "name": "Ninfa",
        "type": "creature",
        "life": 512,
        "attack": 30,
        "count": 35,
        "description": "Espírito da natureza (30⚔️ / 512❤️). Ao morrer em combate, o dano restante que seguiria para a próxima carta na linha de fogo vira cura para as cartas seguintes, até a vida padrão delas. também tem sinergia com Peitoral de Carvalho.",
    }
]

MODIFIERS = [
    {
        'id': 'empty_hand',
        'name': 'Mão Vazia',
        'description': 'Jogadores começam a partida sem nenhuma carta na mão',
        'icon': '🃏',
        'enabled': True
    },
    {
        'id': 'big_hand',
        'name': 'Mão Cheia',
        'description': 'Jogadores começam com 8 cartas na mão (em vez de 5)',
        'icon': '🎴',
        'enabled': True
    },
    {
        'id': 'no_runes',
        'name': 'Sem Runas',
        'description': 'As cartas de Runa não podem reviver do cemitério',
        'icon': '🔷',
        'enabled': True
    },
    {
        'id': 'disable_daycicle',
        'name': 'Desativar Ciclo de Dia/Noite',
        'description': 'Sempre dia ou noite até um jogador alterar',
        'icon': '☀️',
        'enabled': True
    },
    {
        'id': 'fast_cycle',
        'name': 'Crepúsculo Acelerado',
        'description': 'O ciclo dia/noite muda a cada 6 turnos (em vez de 24)',
        'icon': '⏱️',
        'enabled': True
    },
    {
        'id': 'disable_traps',
        'name': 'Desativar Armadilhas',
        'description': 'Não haverá cartas de armadilha no jogo',
        'icon': '🕳️',
        'enabled': True
    },
    {
        'id': 'no_first_round',
        'name': 'Sem Preparação',
        'description': 'Ataques liberados desde o primeiro turno (sem rodada de preparação)',
        'icon': '⚔️',
        'enabled': True
    },
    {
        'id': 'hardcore',
        'name': 'Hardcore',
        'description': 'Jogadores começam com 600 de vida (padrão é 1200)',
        'icon': '💀',
        'enabled': True
    },
    {
        'id': 'bleed_out',
        'name': 'Sangria',
        'description': 'No fim do seu turno, se você não atacou, perde 20 de vida',
        'icon': '🩸',
        'enabled': True
    },
    {
        'id': 'no_legendaries',
        'name': 'Sem Lendas',
        'description': 'Cartas únicas (count 1) não entram no baralho — sem Rei Mago, dragões, etc.',
        'icon': '📜',
        'enabled': True
    },
    {
        'id': 'no_equipment',
        'name': 'Desarmados',
        'description': 'Armas e armaduras não entram no baralho',
        'icon': '🚫',
        'enabled': True
    },
    {
        'id': 'no_spells',
        'name': 'Mordaça',
        'description': 'Feitiços não entram no baralho',
        'icon': '🤐',
        'enabled': True
    },
    {
        'id': 'no_prophet',
        'name': 'Sem Profecia',
        'description': 'A habilidade Profetizar está desativada',
        'icon': '🔮',
        'enabled': True
    },
    {
        'id': 'open_field',
        'name': 'Campo Aberto',
        'description': 'Apenas 1 base de defesa (em vez de 6)',
        'icon': '🏞️',
        'enabled': True
    },
    {
        'id': 'war_front',
        'name': 'Frente de Guerra',
        'description': '5 bases de ataque (em vez de 3)',
        'icon': '🏰',
        'enabled': True
    },
    {
        'id': 'fog_of_war',
        'name': 'Névoa de Guerra',
        'description': 'Criaturas inimigas viram silhueta (sem nome/stats). Logs e avisos de combate também escondem nomes, poder de ataque e vida restante do oponente.',
        'icon': '🌫️',
        'enabled': True
    },
    {
        'id': 'king_hunt',
        'name': 'Caça ao Rei',
        'description': 'Quem eliminar o criador da sala ganha +300 de vida',
        'icon': '👑',
        'enabled': True
    },
]

