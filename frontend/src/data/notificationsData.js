import userAvatar from '../assets/user-1.jpg';

export const notificationsData = [
  {
    id: 1,
    from: 'James Smith',
    subject: 'Kindly check this latest updated',
    excerpt: 'Contrary to popular belief, Lorem Ipsum is not simply random text.',
    content:
      '<p>Hello Andrew,</p><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p><p>Regards,<br/><b>James Smith</b></p>',
    time: '1 hour ago',
    unread: true,
    starred: true,
    important: false,
    label: 'Promotional',
    avatar: userAvatar,
  },
  {
    id: 2,
    from: 'Michael Smith',
    subject: 'Fact that a reader will be distracted.',
    excerpt: 'It has roots in a piece of classical Latin literature from 45 BC.',
    content:
      '<p>Hello Andrew,</p><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p><p>Regards,<br/><b>Michael Smith</b></p>',
    time: '3 hours ago',
    unread: true,
    starred: false,
    important: true,
    label: 'Social',
    avatar: userAvatar,
  },
  {
    id: 3,
    from: 'Robert Smith',
    subject: 'The point of using Lorem Ipsum is that it has a more-or-less normal',
    excerpt: 'Richard McClintock, a Latin professor at Hampden-Sydney.',
    content:
      '<p>Dummy text is also used to demonstrate layouts and typefaces.</p>',
    time: '11 hours ago',
    unread: false,
    starred: false,
    important: false,
    label: 'Promotional',
    avatar: userAvatar,
  },
  {
    id: 4,
    from: 'Maria Garcia',
    subject: 'Contrary to popular belief, Lorem Ipsum is.',
    excerpt: 'Lorem Ipsum passage, and going through.',
    content:
      '<p>Furthermore, it is advantageous when the dummy text is realistic.</p>',
    time: '1 day ago',
    unread: false,
    starred: true,
    important: false,
    label: 'Social',
    avatar: userAvatar,
  },
  {
    id: 5,
    from: 'David Smith',
    subject: 'Literature from 45 BC, making',
    excerpt: 'The standard chunk of Lorem Ipsum used since the 1500s.',
    content:
      '<p>One disadvantage of Lorem Ipsum is that in Latin certain letters appear more frequently.</p>',
    time: '1 day ago',
    unread: false,
    starred: false,
    important: true,
    label: 'Health',
    avatar: userAvatar,
  },
];
