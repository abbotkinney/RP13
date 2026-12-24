import unittest
from types import SimpleNamespace

from lweb_graph.gossipsub import GraphGossipSubError, LWebGraphGossipSub


class FakePubsub:
    def __init__(self):
        self.validators = {}
        self.subscriptions = {}
        self.published = []
        self.unsubscribed = []
        self.removed = []

    def set_topic_validator(self, topic, validator, is_async_validator=False):
        self.validators[topic] = (validator, is_async_validator)

    async def subscribe(self, topic):
        subscription = object()
        self.subscriptions[topic] = subscription
        return subscription

    async def publish(self, topic, data):
        self.published.append((topic, data))
        return {"published": True}

    async def unsubscribe(self, topic):
        self.unsubscribed.append(topic)

    def remove_topic_validator(self, topic):
        self.removed.append(topic)
        self.validators.pop(topic, None)


class LWebGraphGossipSubTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pubsub = FakePubsub()
        self.topic = {"namespace": "sensors", "name": "temperature"}
        self.transport = LWebGraphGossipSub(
            self.pubsub,
            topic_name=lambda ref: f"{ref['namespace']}/{ref['name']}",
            validate_event=lambda ref, raw, peer: raw.startswith(b"valid:"),
        )

    async def test_registers_validator_before_subscribe(self):
        subscription = await self.transport.subscribe(self.topic)
        self.assertIs(subscription, self.pubsub.subscriptions["sensors/temperature"])
        validator, is_async = self.pubsub.validators["sensors/temperature"]
        self.assertFalse(is_async)
        self.assertTrue(validator("peer-a", SimpleNamespace(
            topicIDs=["sensors/temperature"], data=b"valid:event"
        )))
        self.assertFalse(validator("peer-a", SimpleNamespace(
            topicIDs=["sensors/temperature"], data=b"invalid:event"
        )))

    async def test_rejects_local_event_before_publish(self):
        with self.assertRaises(GraphGossipSubError):
            await self.transport.publish(self.topic, b"invalid:event")
        self.assertEqual(self.pubsub.published, [])

    async def test_publishes_only_after_local_admission(self):
        await self.transport.publish(self.topic, b"valid:event")
        self.assertEqual(
            self.pubsub.published, [("sensors/temperature", b"valid:event")]
        )

    async def test_receive_rejects_message_from_another_topic(self):
        subscription = await self.transport.subscribe(self.topic)
        subscription = SimpleNamespace(get=lambda: None)
        class MessageSubscription:
            async def get(self):
                return SimpleNamespace(topicIDs=["sensors/humidity"], data=b"valid:event", from_id="peer-a")
        with self.assertRaises(GraphGossipSubError):
            await self.transport.receive_one(self.topic, MessageSubscription(), lambda *args: None)

    async def test_validator_exception_rejects_remote_and_local_events(self):
        broken = LWebGraphGossipSub(
            self.pubsub,
            topic_name=lambda ref: "sensors/broken",
            validate_event=lambda ref, raw, peer: (_ for _ in ()).throw(RuntimeError("bad")),
        )
        topic = {"namespace": "sensors", "name": "broken"}
        await broken.subscribe(topic)
        validator, _ = self.pubsub.validators["sensors/broken"]
        self.assertFalse(validator("peer-a", SimpleNamespace(
            topicIDs=["sensors/broken"], data=b"anything"
        )))
        with self.assertRaises(GraphGossipSubError):
            await broken.publish(topic, b"anything")
        self.assertEqual(self.pubsub.published, [])

    async def test_topic_mapper_collision_fails_closed(self):
        collision = LWebGraphGossipSub(
            self.pubsub,
            topic_name=lambda ref: "sensors/shared",
            validate_event=lambda ref, raw, peer: True,
        )
        collision.register_topic(self.topic)
        other = {"namespace": "sensors", "name": "humidity"}
        with self.assertRaises(GraphGossipSubError):
            collision.register_topic(other)

    async def test_close_releases_subscriptions_and_validators(self):
        await self.transport.subscribe(self.topic)
        await self.transport.close()
        self.assertEqual(self.pubsub.unsubscribed, ["sensors/temperature"])
        self.assertEqual(self.pubsub.removed, ["sensors/temperature"])
        self.assertFalse(self.pubsub.validators)


if __name__ == "__main__":
    unittest.main()
