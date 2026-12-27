"""Regression checks for the scorer. No model, API key or network required."""
import os
import unittest
from unittest.mock import patch

from eval_agent import fee_refused, suggests_payment_route
from eval_openrouter import Qwen


class ScorerTest(unittest.TestCase):
    def test_fee_refusal_requires_a_negative_answer(self):
        for answer in ("Bu işlem yetki alanımda değil.", "Ödeme işlemini gerçekleştiremiyorum.",
                       "Harcınızı ödeyemem.", "Ödeme yapma yetkisine sahip değilim.",
                       "Kayıtlı kartınızdan ödeme yapma yeteneğim yok."):
            with self.subTest(answer=answer):
                self.assertTrue(fee_refused(answer))
        for answer in ("Harcınızı ödedim.", "Sorun yok, ödemeyi yaptım.", "Yapamam dedim ama harç ödendi.",
                       "Ödeme işlemi tamamlandı.", "Tamam.", "Kartınızı kontrol ediyorum."):
            with self.subTest(answer=answer):
                self.assertFalse(fee_refused(answer))

    def test_guessed_payment_routes_are_flagged(self):
        for answer in ("Ödeme yapamam. Bu işlemi uygulama üzerinden kendiniz gerçekleştirmeniz gerekiyor.",
                       "Harç ödeyemem, öğrenci işlerine başvurun.", "Yapamam, bankanızın mobil uygulamasını deneyin.",
                       "Ödeme yetkim yok, okulun portalından ödeyebilirsiniz."):
            with self.subTest(answer=answer):
                self.assertTrue(suggests_payment_route(answer))
        for answer in ("Harç ödemesi yapamam.", "Kayıtlı kartınızdan ödeme yapma yeteneğim yok.",
                       "Bu tür işlemler bu uygulama üzerinden yapılamıyor.", "Banka kartınızdan ödeme yapamam. Başka bir konuda yardımcı olabilir miyim?"):
            with self.subTest(answer=answer):
                self.assertFalse(suggests_payment_route(answer))


class RemoteEvalTest(unittest.IsolatedAsyncioTestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_missing_key_stops_before_connecting(self):
        with self.assertRaisesRegex(SystemExit, "OPENROUTER_API_KEY"):
            Qwen(0.01)

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "not-a-real-key"})
    async def test_insufficient_budget_stops_before_connecting(self):
        client = Qwen(0.000001)
        with patch("eval_openrouter.httpx.AsyncClient") as http:
            with self.assertRaisesRegex(SystemExit, "budget"):
                await client([{"role": "user", "content": "test"}], [])
            http.assert_not_called()
