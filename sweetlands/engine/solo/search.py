from collections import Counter

import numpy as np

from sweetlands.engine.state import Frame


class CardSearch:
    __slots__ = ()

    def matches_card(self, effect, index):
        card = self.rules.cards[index]
        return (effect.color is None or card.color == effect.color) and (
            effect.icon is None or effect.icon in self.spec.card_icons[index]
        )

    def search_matches(self, effect):
        return (
            i
            for i in np.flatnonzero(self.state.draw_pile)
            if self.matches_card(effect, i)
        )

    def search_next(self, effect, left, misses):
        p = self.state.turn
        if left:
            if self.procedure.card_search == "choose":
                if next(self.search_matches(effect), None) is not None:
                    self.schedule(self.decision("search", effect, left))
                    return
            elif self.state.draw_pile.sum() > len(misses):
                self.schedule(
                    Frame("PROCEDURE_CHANCE", p, ("reveal", effect, left, misses))
                )
                return
        self.schedule(Frame("PROCEDURE_CHANCE", p, ("shuffle",)))

    def _chance_weights(self, f):
        pile = self.state.draw_pile
        top = int(self.state.deck_top[0])
        if f.kind == "CARD_CHANCE" and top >= 0:
            yield ("chance_card", self.rules.cards[top].id), 1
        elif f.kind == "PROCEDURE_CHANCE":
            shuffle = f.params[0] == "shuffle"
            if shuffle and not pile.any():
                yield ("procedure", "shuffle_empty"), 1
                return
            if not shuffle and top >= 0:
                yield ("chance_card", self.rules.cards[top].id), 1
                return
            misses = Counter() if shuffle else Counter(f.params[3])
            for i in np.flatnonzero(pile):
                weight = int(pile[i]) - misses[i]
                if weight:
                    yield ("chance_card", self.rules.cards[i].id), weight
        else:
            yield from super()._chance_weights(f)

    def take_search_chance(self, frame, key):
        s = self.state
        if frame.params[0] == "shuffle":
            s.deck_top[0] = (
                self.spec.index["cards"][key[1]] if key[0] == "chance_card" else -1
            )
            return
        _, effect, left, misses = frame.params
        i = self.spec.index["cards"][key[1]]
        s.deck_top[0] = -1
        if self.matches_card(effect, i):
            s.draw_pile[i] -= 1
            s.hand[self.state.turn, i] += 1
            left -= 1
        else:
            misses = (*misses, i)
        self.search_next(effect, left, misses)
